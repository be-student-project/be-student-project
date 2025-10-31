import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Tuple, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine, Sequence, RowMapping, URL, select, text
from sqlalchemy.dialects.mssql import information_schema

from .entity import mock_sensors_tables

load_dotenv("../../../.env")

URL_OBJECT = URL.create(
    drivername=os.getenv("DB_DRV"),
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PSW"),
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    database=os.getenv("DB_NAME"),
)

LLM_URL_OBJECT = URL_OBJECT.set(username=os.getenv("DB_LLM_USER")).set(password=os.getenv("DB_LLM_PSW"))

# echo prints logs to the terminal
ENGINE = create_engine(URL_OBJECT, echo=True)
LLM_ENGINE = create_engine(LLM_URL_OBJECT, echo=True)

# create read-only user for LLM
def create_llm_database_user() -> None:
    """
    Ensure read-only LLM user exists and has SELECT on the target database.
    """
    with ENGINE.connect() as conn:
        llm_user = os.getenv("DB_LLM_USER")
        host = os.getenv("DB_HOST")
        conn.execute(
            text(f"CREATE USER IF NOT EXISTS "
            f"'{llm_user}'@'{host}' IDENTIFIED BY '{os.getenv('DB_LLM_PSW')}'"))
        # currently only gets permissions on specified db, not all dbs.
        # should ignore if privileges already exist
        conn.execute(text(f"GRANT SELECT ON {os.getenv('DB_NAME')}.* TO '{llm_user}'@'{host}'"))
        # refresh privileges
        conn.execute(text("FLUSH PRIVILEGES"))

def get_database_schema_tables() -> list[dict[str, Any]]:
    """
    Return a flattened list of columns for all tables in the current schema
    """
    with LLM_ENGINE.connect() as conn:
        result = conn.execute(
            # currently only has permissions on specified db, not all dbs
            select(information_schema.columns).where(table_schema=os.getenv("DB_NAME")).
            order_by(information_schema.tables.name).order_by(information_schema.tables.ordinal_position)).all()
    return _sequence_row_to_list_dict(result)

def llm_select_query(query : str) -> list[dict[str, Any]]:
    """
    Execute a read-only SELECT query via the LLM user.
    """
    with LLM_ENGINE.connect() as conn:
        result = conn.execute(text(query)).all()
    return _sequence_row_to_list_dict(result)

def ping_llm() -> Tuple[bool, str]:
    """
    Check read-only connectivity by executing SELECT 1 as the LLM user.
    """
    try:
        with LLM_ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as e:
        return False, str(e)

def _sequence_row_to_list_dict(sequence : Sequence[RowMapping]) -> list[dict[str, Any]]:
    l = [dict] * len(sequence)
    for i, r in enumerate(sequence):
        l[i] = dict(r)
    return l


# only root database connections below

DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"
TIMESTAMP_MIN = datetime.strptime("1970-01-02 00:00:01+00:00", DATE_FORMAT)
TIMESTAMP_MAX = datetime.strptime("2038-01-18 03:14:07+00:00", DATE_FORMAT)

sensors = mock_sensors_tables.MockSensors
readings = mock_sensors_tables.MockSensorReadings

def get_all_sensors() -> list[dict]:
    """
    List all sensors from the mock model.
    """
    with ENGINE.connect() as conn:
        result = conn.execute(select(sensors)).mappings().all()
    return _sequence_row_to_list_dict(result)

def get_sensor(sensor_id : int) -> dict[str, Any]:
    """
    Fetch a single sensor by id from the mock model.
    """
    with ENGINE.connect() as conn:
        result = conn.execute(select(sensors).where(sensors.id == sensor_id)).mappings().one()
    return dict(result)

def handle_date_string(date_str: str) -> Optional[datetime]:
    """
    Parse YYYY-mm-dd HH:MM:SS±HH:MM to a timezone-aware datetime, or None.
    """
    try:
        return datetime.strptime(date_str, DATE_FORMAT)
    except Exception:
        return None

def is_within_timestamp_range(date: datetime) -> bool:
    """
    True if a datetime falls in the accepted range (UTC epoch+1d .. 2038 limit).
    """
    return not (date < TIMESTAMP_MIN or date > TIMESTAMP_MAX)

def get_sensor_readings(sensor_id: int, start_date_str: str, end_date_str: str) -> List[Dict[str, Any]] | None:
    """
    Fetch sensor readings within an optional time window. Returns None if the
    start/end time zones differ and cannot be reconciled.
    """
    start_date = handle_date_string(start_date_str)
    end_date = handle_date_string(end_date_str)

    start_tz = start_date.utcoffset() if start_date else None
    end_tz = end_date.utcoffset() if end_date else None

    tz_out: Optional[timedelta] = None
    is_start_null = start_date is None or not is_within_timestamp_range(start_date)
    is_end_null = end_date is None or not is_within_timestamp_range(end_date)

    if start_tz != end_tz:
        return None

    if is_start_null and is_end_null:
        start_date = TIMESTAMP_MIN
        end_date = TIMESTAMP_MAX
    elif is_end_null:
        end_date = TIMESTAMP_MAX
        tz_out = start_tz
    elif is_start_null:
        start_date = TIMESTAMP_MIN
        tz_out = end_tz
    else:
        tz_out = start_tz

    if start_date > end_date:
        end_date = TIMESTAMP_MAX

    with ENGINE.connect() as conn:
        rows = conn.execute(
            select(readings)
            .join_from(readings, sensors)
            .where(sensors.id == sensor_id)
            .where(readings.date >= start_date)
            .where(readings.date <= end_date)
        ).mappings().all()

    data = _sequence_row_to_list_dict(rows)

    if tz_out:
        offset = tz_out - datetime.now().astimezone().utcoffset()
        for r in data:
            if "date" in r:
                r["date"] = r["date"] + offset

    return data
