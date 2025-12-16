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
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

from sqlalchemy import create_engine, insert, text, Text, Column, Table, Integer, Boolean, inspect, Double, String, MetaData, DateTime, func
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import URL
from sqlalchemy.engine.url import make_url
from sqlalchemy.types import TypeEngine, TypeDecorator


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


DB_POOL_RECYCLE = int(_env("DB_POOL_RECYCLE", "3600"))
ADMIN_URL = _build_admin_url()
LLM_URL = _build_llm_url(ADMIN_URL)

ENGINE = create_engine(ADMIN_URL, pool_pre_ping=True, pool_recycle=DB_POOL_RECYCLE)
LLM_ENGINE = create_engine(LLM_URL, pool_pre_ping=True, pool_recycle=DB_POOL_RECYCLE)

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

"""
---------- SENSOR QUERY SECTION ----------
"""

def _load_sensor_config() -> List[Dict[str, Any]]:
    """
    Load the shared machine configuration.
    """
    config_path = os.path.join(os.path.dirname(__file__), "../machine_config.json")
    if not os.path.exists(config_path):
        return []
    try:
        import json
        with open(config_path, "r") as f:
            return json.load(f)
    except Exception:
        return []

def get_all_sensors() -> List[Dict[str, Any]]:
    """
    Return a list of all sensors across all known machines.
    
    Generates synthetic sensor IDs based on (MachineIndex * 1000) + ConfigIndex.
    """
    config = _load_sensor_config()
    machines = _get_machine_names()
    sensors = []
    
    for m_idx, machine in enumerate(machines, start=1):
        for c_idx, item in enumerate(config, start=1):
            sid = m_idx * 1000 + c_idx
            sensors.append({
                "id": str(sid),
                "sensor_id": str(sid),  # For compatibility
                "name": f"{machine}.{item['name']}",
                "machine": machine,
                "column": item["name"],
                "group": item.get("group", "Unknown"),
                "type": item.get("type", "float"),
                "location": f"{machine} / {item.get('group', 'Unknown')}"
            })
    return sensors

def _get_machine_names() -> List[str]:
    """
    Introspect database to find Machine tables.
    """
    insp = inspect(ENGINE)
    tables = insp.get_table_names()
    # Filter for tables that look like machines (this relies on convention)
    # or rely on environment. Let's rely on tables starting with 'Machine'.
    return sorted([t for t in tables if t.startswith("Machine")])

def get_sensor(sensor_id: int) -> Optional[Dict[str, Any]]:
    """
    Get details for a single sensor by ID.
    """
    all_s = get_all_sensors()
    sid_str = str(sensor_id)
    return next((s for s in all_s if s["id"] == sid_str), None)

def get_sensor_readings(sensor_id: int, start: Optional[datetime] = None, end: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """
    Get readings for a specific sensor.
    """
    sensor = get_sensor(sensor_id)
    if not sensor:
        return []

    machine = sensor["machine"]
    col_name = sensor["column"]
    
    # Sanitize column name to prevent injection (though derived from config)
    if not col_name.isalnum() and "_" not in col_name:
        return []

    query = f"SELECT created_at, `{col_name}` FROM `{machine}` WHERE 1=1"
    params = {}
    
    if start:
        query += " AND created_at >= :start"
        params["start"] = start
    if end:
        query += " AND created_at <= :end"
        params["end"] = end
        
    query += " ORDER BY created_at DESC LIMIT 100"

    with LLM_ENGINE.connect() as conn:
        rows = conn.execute(text(query), params).mappings().all()
        
    results = []
    for r in rows:
        val = r.get(col_name)
        if val is not None:
            results.append({
                "id": 0, # Placeholder
                "sensor_id": sensor_id,
                "timestamp": r["created_at"].isoformat() if r["created_at"] else None,
                "value": val,
                "unit": "" # Unit unknown
            })
            
    return results


"""
---------- LLM QUERY SECTION ----------
"""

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

"""
---------- DYNAMIC MACHINE TABLE SECTION ----------
"""

class TruncatingString(TypeDecorator):
    """
    A custom type that automatically truncates data to the specified length
    before inserting into the database to prevent 'Data too long' errors.
    """
    impl = String
    cache_ok = True

    def __init__(self, length=255, **kwargs):
        self.length = length
        super().__init__(length, **kwargs)

    def process_bind_param(self, value, dialect):
        if value is not None and len(value) > self.length:
            return value[:self.length]
        return value

SQL_NUMBER_TYPE_MAPPING : Dict[type, TypeEngine] = {
    int: Integer,
    float: Double,
    bool: Boolean,
    str: TruncatingString(255),
    datetime: DateTime(timezone=True)
}

def _build_table(row_schema: Dict[str, type]) -> List[Column]:
    """
    Build the row schema for a table.

    The table is built with:
    1. 'id' (Integer, Primary Key, Auto Increment) as the first column.
    2. 'created_at' (DateTime) as the second, taken from recorder.py when the row was initially received.
    3. Columns defined in row_schema (mapped to SQL types).
    """
    columns = [Column("id", Integer, primary_key=True, autoincrement=True)]

    for k, v in row_schema.items():
        columns.append(Column(k, SQL_NUMBER_TYPE_MAPPING.get(v, Text)))

    return columns

def add_machine_table(name: str, row_schema: Dict[str, type]) -> Tuple[bool, str]:
    """
    SQLAlchemy ORM-integrated dynamic creation of tables per machine (1 machine per sensor).

    If the schema is changed anytime after creation, the tables have to be manually dropped for future row
    insertions to work.
    """
    if inspect(ENGINE).has_table(name):
        return False, str("Table " + name + " already exists")

    columns = _build_table(row_schema)
    metadata = MetaData()
    try:
        Table(name, metadata, *columns).metadata.create_all(ENGINE)
        return True, str("Table " + name + " created")
    except Exception as e:
        return False, str(e)


def add_machine_table_row(table_name: str, row_schema: Dict[str, type], batched_row_data: List[Dict[str, Any]]) -> Tuple[bool, str]:
    """
    Adds rows to a dynamically created table. Must include the machine name which was used for the table name alongside
    a dictionary which exactly matches the original schema in ordering, labeling, and types.

    Needs to rebuild the table the same as in add_machine_table to properly reflect the TruncatingString type.
    """
    table = Table(table_name, MetaData(), *_build_table(row_schema))
    try:
        with ENGINE.begin() as conn:
            conn.execute(insert(table), batched_row_data)
        return True, str(str(len(batched_row_data)) + " row(s) added to " + table_name)
    except Exception as e:
        return False, str(e)
