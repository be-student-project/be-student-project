import os
from datetime import datetime, timedelta

from dotenv import load_dotenv
from sqlalchemy import create_engine, Sequence, RowMapping, URL, select, text
from sqlalchemy.dialects.mssql import information_schema

from entity import mock_sensors_tables

load_dotenv("../../.env")

URL_OBJECT = URL.create(
    drivername=os.getenv("DB_DRV"),
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PSW"),
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    database=os.getenv("DB_NAME")
)

LLM_URL_OBJECT = URL_OBJECT.set(username=os.getenv("DB_LLM_USER")).set(password=os.getenv("DB_LLM_PSW"))

# echo prints logs to the terminal
ENGINE = create_engine(URL_OBJECT, echo=True)
LLM_ENGINE = create_engine(LLM_URL_OBJECT, echo=True)

# create read-only user for LLM; should only be used on startup but won't cause adverse behavior regardless
def create_llm_database_user():
    # transaction
    with ENGINE.begin() as conn:
        conn.execute(
            text(f"CREATE USER IF NOT EXISTS "
            f"'{os.getenv('DB_LLM_USER')}'@'{os.getenv('DB_HOST')}' IDENTIFIED BY '{os.getenv('DB_LLM_PSW')}'"))
        # currently only gets permissions on specified db, not all dbs.
        # should ignore if privileges already exist
        conn.execute(text(f"GRANT SELECT ON {os.getenv('DB_NAME')}.* TO '{os.getenv('DB_LLM_USER')}'@'{os.getenv('DB_HOST')}'"))
        # refresh privileges
        conn.execute(text("FLUSH PRIVILEGES"))

def fetch_db_schema_tables() -> list[dict]:
    with LLM_ENGINE.connect() as conn:
        result = conn.execute(
            # currently only gets permissions on specified db, not all dbs
            select(information_schema.columns).where(table_schema=os.getenv("DB_NAME")).
            order_by(information_schema.tables.name).order_by(information_schema.tables.ordinal_position)).all()
    return __convert_sequence_to_python_types(result)

def fetch_llm_db_login() -> list:
    with LLM_ENGINE.connect() as conn:
        result = conn.execute(text(f"SHOW GRANTS FOR CURRENT_USER")).all()
    converted_result = __convert_sequence_to_python_types(result)
    converted_result.append(dict({"database_url": LLM_URL_OBJECT}))
    return converted_result



# only root database connections below

# '%z' follows this format: '±HHMM[SS[.ffffff]]'
# can optionally take ':' as separator, e.g '+03:00'.
# full format: YYYY-mm-dd [HH:MM:SS±HHMM[SS[.ffffff]]]
# symbols within brackets are optional
DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"
# add 1 day to min and deduct 1 day from max to lazily account for timezone conversions
TIMESTAMP_MIN = datetime.strptime("1970-01-02 00:00:01+00:00", DATE_FORMAT)
TIMESTAMP_MAX = datetime.strptime("2038-01-18 03:14:07+00:00", DATE_FORMAT)

sensors = mock_sensors_tables.MockSensors
readings = mock_sensors_tables.MockSensorReadings

def __convert_sequence_to_python_types(sequence : Sequence[RowMapping]) -> list[dict]:
    l = [dict] * len(sequence)
    for i, r in enumerate(sequence):
        l[i] = dict(r)
    return l

def get_all_sensors() -> list[dict]:
    with ENGINE.connect() as conn:
        result = conn.execute(
            select(sensors)
        # mappings converts rows to "readable" format
        ).mappings().all()
    return __convert_sequence_to_python_types(result)

#l = get_all_sensors()
#assert l.__class__ == list
#assert l[0].__class__ == dict
#print(l)

def get_sensor(sensor_id : int) -> dict:
    with ENGINE.connect() as conn:
        result = conn.execute(
            select(sensors).
            where(sensors.id == sensor_id)
        # mappings converts rows to "readable" format
        ).mappings().one()
    return dict(result)

#assert get_sensor(1).__class__ == dict



# maybe more robust handling? currently null is converted to TIMESTAMP_MIN or TIMESTAMP_MAX
def handle_date_string(date_str : str) -> datetime:
    date : datetime | None = None
    try:
        date = datetime.strptime(date_str, DATE_FORMAT)
    finally:
        return date

def is_within_timestamp_range(date : datetime) -> bool:
    if date < TIMESTAMP_MIN or date > TIMESTAMP_MAX:
        return False
    else:
        return True

# function will return results in the server's timezone if input is null or missing time zone.
# returns null only if start and end timezones don't match
def get_sensor_readings(sensor_id : int, start_date_str : str, end_date_str : str) -> list:
    start_date : datetime = handle_date_string(start_date_str)
    end_date : datetime = handle_date_string(end_date_str)

    start_date_tz : timedelta | None = None
    end_date_tz : timedelta | None = None

    tz_to_add_to_result : timedelta | None = None

    # bools used to identify whether start or end dates are going to be replaced by defaults
    is_start_date_null : bool = False
    is_end_date_null : bool = False

    if not start_date:
        is_start_date_null = True
    else:
        start_date_tz = start_date.utcoffset()
        if not is_within_timestamp_range(start_date):
            is_start_date_null = True

    if not end_date:
        is_end_date_null = True
    else:
        end_date_tz = end_date.utcoffset()
        if not is_within_timestamp_range(end_date):
            is_end_date_null = True

    # add better error response?
    if start_date_tz != end_date_tz:
        return None

    # these conditions set default values and determine which timezone to send the results back in
    if is_start_date_null or is_end_date_null:
        if is_start_date_null and is_end_date_null:
            start_date = TIMESTAMP_MIN
            end_date = TIMESTAMP_MAX
        elif is_end_date_null:
            end_date = TIMESTAMP_MAX
            tz_to_add_to_result = start_date_tz
        else:
            start_date = TIMESTAMP_MIN
            tz_to_add_to_result = end_date_tz
    else:
        # only need to look at one
        tz_to_add_to_result = start_date_tz

    if start_date > end_date:
        end_date = TIMESTAMP_MAX


    with ENGINE.connect() as conn:
        result = conn.execute(
            select(readings).join_from(readings, sensors).
            where(sensors.id == sensor_id).
            where(readings.date >= start_date).
            where(readings.date <= end_date)
        # mappings converts rows to "readable" format
        ).mappings().all()
        converted_result : list[dict] = __convert_sequence_to_python_types(result)

        # convert back to input timezone. hardcoded, fix?
        if tz_to_add_to_result:
            for r in converted_result:
                r['date'] += (tz_to_add_to_result - datetime.now().astimezone().utcoffset())

    return converted_result

#print(get_sensor_readings(1, "2020-01-01 00:00:00+03:00", "2025-10-07 03:14:07"))

