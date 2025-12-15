"""
Database accessors for MCP tools and readiness checks.

Features
- Admin and read-only engines derived from environment.
- Startup reconciliation of the LLM read-only user, including host variants.
- Schema introspection utilities.
- Safe, read-only SELECT execution for tools with bounded execution time.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import create_engine, select, text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import URL
from sqlalchemy.engine.url import make_url

from .entity import mock_sensors_tables


def _env(key: str, default: str) -> str:
    """
    Return the environment variable or a default if unset or empty.
    """
    v = os.getenv(key)
    return default if v is None or v == "" else v


def _int_or_none(s: Optional[str]) -> Optional[int]:
    """
    Convert a string to int or return None if falsy/invalid.
    """
    if not s:
        return None
    try:
        return int(s)
    except Exception:
        return None


def _build_admin_url() -> URL:
    """
    Build the admin connection URL (root or app user) from DB_URL or discrete env parts.
    """
    direct = os.getenv("DB_URL")
    if direct:
        return make_url(direct)
    return URL.create(
        drivername=_env("DB_DRV", "mysql+mysqldb"),
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PSW"),
        host=_env("DB_HOST", "db"),
        port=_int_or_none(os.getenv("DB_PORT")),
        database=_env("DB_NAME", ""),
    )


def _build_llm_url(admin: URL) -> URL:
    """
    Build the read-only LLM URL from DB_LLM_URL, or by swapping credentials on the admin URL.
    """
    direct = os.getenv("DB_LLM_URL")
    if direct:
        return make_url(direct)
    user = os.getenv("DB_LLM_USER")
    psw = os.getenv("DB_LLM_PSW")
    if user and psw:
        return admin.set(username=user, password=psw)
    return admin


def _auth_plugin() -> str:
    """
    Resolve the authentication plugin for the LLM user.
    """
    v = os.getenv("DB_LLM_AUTH_PLUGIN", "caching_sha2_password").strip()
    return v or "caching_sha2_password"


# 'fault' is not an execution error, it's a type of information context
class LogType(Enum):
    """
    Enum for LLM logging types used in database operations.
    """
    FAULT = "FAULT"
    RESPONSE = "RESPONSE"

    # probably not needed
#    @classmethod
#    def from_string(cls, value: str) -> 'LogType':
#        """
#        Convert string to LogType, raising ValueError if invalid
#        """
#        for log_type in cls:
#            if log_type.value == value:
#                return log_type
#        raise ValueError(f"Invalid log type: {value}")


DB_POOL_RECYCLE = int(_env("DB_POOL_RECYCLE", "3600"))
ADMIN_URL = _build_admin_url()
LLM_URL = _build_llm_url(ADMIN_URL)

ENGINE = create_engine(ADMIN_URL, pool_pre_ping=True, pool_recycle=DB_POOL_RECYCLE)
LLM_ENGINE = create_engine(LLM_URL, pool_pre_ping=True, pool_recycle=DB_POOL_RECYCLE)

DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"
TIMESTAMP_MIN = datetime.strptime("1970-01-02 00:00:01+00:00", DATE_FORMAT)
TIMESTAMP_MAX = datetime.strptime("2038-01-18 03:14:07+00:00", DATE_FORMAT)

sensors = mock_sensors_tables.MockSensors
readings = mock_sensors_tables.MockSensorReadings


def _rows(rows: Any) -> List[Dict[str, Any]]:
    """
    Convert a SQLAlchemy mappings() result into a list of dicts.
    """
    return [dict(r) for r in rows]


def admin_ping() -> bool:
    """
    Health probe for the admin engine.
    """
    try:
        with ENGINE.connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def _ensure_llm_for_host(conn, user: str, psw: str, host: str, plugin: str, dbname: str) -> None:
    """
    Create or alter the LLM read-only user for a given host and grant SELECT on the target database.
    """
    exists = conn.execute(
        text("SELECT 1 FROM mysql.user WHERE user=:u AND host=:h"),
        {"u": user, "h": host},
    ).first()

    def _identified_clause() -> str:
        if plugin == "mysql_native_password":
            return "IDENTIFIED WITH mysql_native_password BY :psw"
        if plugin == "caching_sha2_password":
            return "IDENTIFIED WITH caching_sha2_password BY :psw"
        return "IDENTIFIED BY :psw"

    if exists:
        conn.execute(text(f"ALTER USER `{user}`@'{host}' {_identified_clause()}"), {"psw": psw})
    else:
        conn.execute(text(f"CREATE USER `{user}`@'{host}' {_identified_clause()}"), {"psw": psw})

    conn.execute(text(f"GRANT SELECT ON `{dbname}`.* TO `{user}`@'{host}'"))


def ensure_llm_user_with_retry(timeout: float = 180.0, interval: float = 2.0) -> None:
    """
    Ensure the read-only LLM user exists with proper auth plugin and SELECT grants.
    Retries until timeout, then raises the last exception if unsuccessful.
    """
    user = os.getenv("DB_LLM_USER")
    psw = os.getenv("DB_LLM_PSW")
    if not (user and psw):
        return

    dialect = ADMIN_URL.get_backend_name()
    if not (dialect.startswith("mysql") or dialect.startswith("mariadb")):
        return

    plugin = _auth_plugin()
    dbname = ADMIN_URL.database or ""
    deadline = time.monotonic() + timeout
    last: Optional[Exception] = None

    while time.monotonic() < deadline:
        try:
            with ENGINE.begin() as conn:
                _ensure_llm_for_host(conn, user, psw, "%", plugin, dbname)
                _ensure_llm_for_host(conn, user, psw, "localhost", plugin, dbname)
                conn.execute(text("FLUSH PRIVILEGES"))

            with LLM_ENGINE.connect() as c:
                c.execute(text("SELECT 1"))
            return
        except Exception as e:
            last = e
            time.sleep(max(0.2, interval))

    if last:
        raise last


# TODO: need to add some form of persistence, such as a session id, from the server
def initialize_llm_logging_table() -> None:
    """
    Create llm_logging table with ENUM values dynamically built from LogType enum.
    """
    enum_values = "'" + "', '".join([t.value for t in LogType]) + "'"
    with ENGINE.begin() as conn:
        conn.execute(text(
            f"CREATE TABLE IF NOT EXISTS llm_logging ("
            f"id INT AUTO_INCREMENT, type ENUM({enum_values}),"
            f" message TEXT, time TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(id))"))


def insert_llm_log(log_type: LogType, msg: str) -> None:
    """
    Insert a log entry with the specified type and message.
    """
    with ENGINE.begin() as conn:
        # raw table creation and reference is the only modular approach
        conn.execute(text("INSERT INTO llm_logging (type, message) VALUES (:type, :msg)"), {"type": log_type.value, "msg": msg})


def get_database_schema_tables() -> List[Dict[str, Any]]:
    """
    Introspect tables and columns visible to the read-only engine.
    Returns a flat list of dicts with schema, table, column, type, nullable, default.
    """
    insp = sa_inspect(LLM_ENGINE)
    out: List[Dict[str, Any]] = []
    schemas = [os.getenv("DB_SCHEMA")] if os.getenv("DB_SCHEMA") else [None]
    for schema in schemas:
        for t in insp.get_table_names(schema=schema):
            for col in insp.get_columns(t, schema=schema):
                out.append(
                    {
                        "schema": schema or "",
                        "table": t,
                        "column": col.get("name"),
                        "type": str(col.get("type")),
                        "nullable": bool(col.get("nullable")),
                        "default": col.get("default"),
                    }
                )
    return out


def _inject_max_exec_hint(query: str, ms: int) -> str:
    """
    Inject a MAX_EXECUTION_TIME optimizer hint into a SELECT statement.
    """
    q = query.lstrip()
    if not q.lower().startswith("select"):
        return query
    return "SELECT /*+ MAX_EXECUTION_TIME({}) */ ".format(ms) + q[len("select "):]


def _reject_dangerous_sql(q: str) -> None:
    """
    Reject queries that are not simple single-statement SELECTs or contain known unsafe constructs.
    """
    lower = q.strip().lower()
    if not lower.startswith("select"):
        raise ValueError("Only SELECT queries are allowed")
    if ";" in lower.strip().rstrip(";"):
        raise ValueError("Multiple statements are not allowed")
    banned = (" into outfile ", " into dumpfile ", " load_file(", " sys.", " information_schema.processlist")
    if any(b in lower for b in banned):
        raise ValueError("Query contains forbidden constructs")


def llm_select_query(query: str, max_ms: int = 5000) -> List[Dict[str, Any]]:
    """
    Execute a bounded, read-only SELECT query through the LLM engine.
    A MAX_EXECUTION_TIME hint is injected to help avoid long-running scans.
    """
    q = query or ""
    _reject_dangerous_sql(q)
    hinted = _inject_max_exec_hint(q, max_ms)
    with LLM_ENGINE.connect() as conn:
        rows = conn.execute(text(hinted)).mappings().all()
    return _rows(rows)


def ping_llm() -> Tuple[bool, str]:
    """
    Health probe for the read-only engine.
    """
    try:
        with LLM_ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as e:
        return False, str(e)


def get_all_sensors() -> List[Dict[str, Any]]:
    """
    Return all sensor rows using the admin engine.
    """
    with ENGINE.connect() as conn:
        rows = conn.execute(select(sensors)).mappings().all()
    return _rows(rows)


def get_sensor(sensor_id: int) -> Dict[str, Any]:
    """
    Return a single sensor by id using the admin engine.
    """
    with ENGINE.connect() as conn:
        row = conn.execute(select(sensors).where(sensors.id == sensor_id)).mappings().one()
    return dict(row)


def _parse_date(s: str) -> Optional[datetime]:
    """
    Parse a timestamp in DATE_FORMAT or return None.
    """
    try:
        return datetime.strptime(s, DATE_FORMAT)
    except Exception:
        return None


def _in_range(dt: datetime) -> bool:
    """
    Validate the timestamp is within supported bounds.
    """
    return not (dt < TIMESTAMP_MIN or dt > TIMESTAMP_MAX)


def get_sensor_readings(sensor_id: int, start_date_str: str, end_date_str: str) -> List[Dict[str, Any]] | None:
    """
    Retrieve sensor readings for a sensor id within an optional time interval.
    If inputs are missing or invalid, defaults expand to the supported range.
    Offsets are normalized to preserve relative local offsets when applicable.
    """
    start = _parse_date(start_date_str)
    end = _parse_date(end_date_str)
    stz = start.utcoffset() if start else None
    etz = end.utcoffset() if end else None
    tz_out: Optional[timedelta] = None

    s_bad = start is None or not _in_range(start)
    e_bad = end is None or not _in_range(end)

    if stz != etz:
        return None
    if s_bad and e_bad:
        start = TIMESTAMP_MIN
        end = TIMESTAMP_MAX
    elif e_bad:
        end = TIMESTAMP_MAX
        tz_out = stz
    elif s_bad:
        start = TIMESTAMP_MIN
        tz_out = etz
    else:
        tz_out = stz

    if start > end:
        end = TIMESTAMP_MAX

    with ENGINE.connect() as conn:
        rows = (
            conn.execute(
                select(readings)
                .join_from(readings, sensors)
                .where(sensors.id == sensor_id)
                .where(readings.date >= start)
                .where(readings.date <= end)
            )
            .mappings()
            .all()
        )

    data = _rows(rows)

    def _to_iso(dt: datetime) -> str:
        try:
            if dt.tzinfo is None:
                return dt.isoformat() + "+00:00"
            return dt.isoformat()
        except Exception:
            return str(dt)

    if tz_out:
        offset = tz_out - datetime.now().astimezone().utcoffset()
        for r in data:
            d = r.get("date")
            if isinstance(d, datetime):
                r["date"] = _to_iso(d + offset)
    else:
        for r in data:
            d = r.get("date")
            if isinstance(d, datetime):
                r["date"] = _to_iso(d)

    return data
