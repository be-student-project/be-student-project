"""
Database accessors for MCP tools and readiness checks.

Features:
- Admin and read-only engines derived from environment.
- Startup reconciliation of the LLM read-only user, including host variants.
- Schema introspection utilities.
- Safe, read-only SELECT execution for tools.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import create_engine, select, text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import URL
from sqlalchemy.engine.url import make_url

from .entity import mock_sensors_tables


def _env(key: str, default: str) -> str:
    v = os.getenv(key)
    return default if v is None or v == "" else v


def _int_or_none(s: Optional[str]) -> Optional[int]:
    if not s:
        return None
    try:
        return int(s)
    except Exception:
        return None


def _build_admin_url() -> URL:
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
    direct = os.getenv("DB_LLM_URL")
    if direct:
        return make_url(direct)
    user = os.getenv("DB_LLM_USER")
    psw = os.getenv("DB_LLM_PSW")
    if user and psw:
        return admin.set(username=user, password=psw)
    return admin


def _auth_plugin() -> str:
    # Prefer modern default; can be overridden with DB_LLM_AUTH_PLUGIN
    v = os.getenv("DB_LLM_AUTH_PLUGIN", "caching_sha2_password").strip()
    return v or "caching_sha2_password"


DB_POOL_RECYCLE = int(_env("DB_POOL_RECYCLE", "3600"))
ADMIN_URL = _build_admin_url()
LLM_URL = _build_llm_url(ADMIN_URL)

# IMPORTANT: pass URL objects directly to create_engine to avoid password redaction in str(URL)
ENGINE = create_engine(ADMIN_URL, pool_pre_ping=True, pool_recycle=DB_POOL_RECYCLE)
LLM_ENGINE = create_engine(LLM_URL, pool_pre_ping=True, pool_recycle=DB_POOL_RECYCLE)

DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"
TIMESTAMP_MIN = datetime.strptime("1970-01-02 00:00:01+00:00", DATE_FORMAT)
TIMESTAMP_MAX = datetime.strptime("2038-01-18 03:14:07+00:00", DATE_FORMAT)

sensors = mock_sensors_tables.MockSensors
readings = mock_sensors_tables.MockSensorReadings


def _rows(rows: Any) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]


def admin_ping() -> bool:
    try:
        with ENGINE.connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def _ensure_llm_for_host(conn, user: str, psw: str, host: str, plugin: str, dbname: str) -> None:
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


def get_database_schema_tables() -> List[Dict[str, Any]]:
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


def llm_select_query(query: str) -> List[Dict[str, Any]]:
    q = query.strip().lower()
    if not q.startswith("select"):
        raise ValueError("Only SELECT queries are allowed")
    with LLM_ENGINE.connect() as conn:
        rows = conn.execute(text(query)).mappings().all()
    return _rows(rows)


def ping_llm() -> Tuple[bool, str]:
    try:
        with LLM_ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as e:
        return False, str(e)


def get_all_sensors() -> List[Dict[str, Any]]:
    with ENGINE.connect() as conn:
        rows = conn.execute(select(sensors)).mappings().all()
    return _rows(rows)


def get_sensor(sensor_id: int) -> Dict[str, Any]:
    with ENGINE.connect() as conn:
        row = conn.execute(select(sensors).where(sensors.id == sensor_id)).mappings().one()
    return dict(row)


def _parse_date(s: str) -> Optional[datetime]:
    try:
        return datetime.strptime(s, DATE_FORMAT)
    except Exception:
        return None


def _in_range(dt: datetime) -> bool:
    return not (dt < TIMESTAMP_MIN or dt > TIMESTAMP_MAX)


def get_sensor_readings(sensor_id: int, start_date_str: str, end_date_str: str) -> List[Dict[str, Any]] | None:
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
        rows = conn.execute(
            select(readings)
            .join_from(readings, sensors)
            .where(sensors.id == sensor_id)
            .where(readings.date >= start)
            .where(readings.date <= end)
        ).mappings().all()
    data = _rows(rows)
    if tz_out:
        offset = tz_out - datetime.now().astimezone().utcoffset()
        for r in data:
            if "date" in r and isinstance(r["date"], datetime):
                r["date"] = r["date"] + offset
    return data
