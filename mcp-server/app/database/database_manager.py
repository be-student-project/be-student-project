import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, Sequence, RowMapping, URL, select
from datetime import datetime, timedelta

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

# echo prints logs to the terminal
ENGINE = create_engine(URL_OBJECT, echo=True)

DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"
# add 1 day to min and deduct 1 day from max to lazily account for time zone conversions
TIMESTAMP_MIN = datetime(1970, 1, 2, 0, 0, 1)
TIMESTAMP_MAX = datetime(2038, 1, 18, 3, 14, 7)

sensors = mock_sensors_tables.MockSensors
readings = mock_sensors_tables.MockSensorReadings

def __convert_sequence_to_python_types(sequence : Sequence[RowMapping]) -> list:
    l = [dict] * len(sequence)
    for i, r in enumerate(sequence):
        l[i] = dict(r)
    return l

def get_all_sensors() -> list:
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

def get_all_sensor_readings(sensor_id : int) -> list:
    with ENGINE.connect() as conn:
        result = conn.execute(
            select(readings).join_from(readings, sensors).
            where(sensors.id == sensor_id)
        # mappings converts rows to "readable" format
        ).mappings().all()
    return __convert_sequence_to_python_types(result)

#l = get_sensor_readings(1)
#assert l.__class__ == list
#assert l[0].__class__ == dict
#print(l)



# maybe more robust handling? currently null is converted to TIMESTAMP_MIN or TIMESTAMP_MAX
def handle_date_string(date_str : str) -> datetime:
    date : datetime | None = None
    try:
        date = datetime.strptime(date_str, DATE_FORMAT)
    finally:
        return date


def handle_date(date : datetime) -> datetime:
    # save utc offset (if exists) before removing. mysql does not take time zone
    offset: timedelta = date.utcoffset()
    # convert to expected format, excluding microseconds
    date = datetime(date.year, date.month, date.day, date.hour, date.minute,
                          date.second)

    if offset:
        date -= (offset - datetime.now().astimezone().utcoffset())
    else:
        date -= datetime.now().astimezone().utcoffset()
    return date

def date_within_range(date : datetime) -> bool:
    if date < TIMESTAMP_MIN or date > TIMESTAMP_MAX:
        return False
    else:
        return True

def get_sensor_readings(sensor_id : int, start_date_str : str, end_date_str : str) -> list:
    start_date : datetime = handle_date_string(start_date_str)
    end_date : datetime = handle_date_string(end_date_str)

    if not start_date:
        start_date = TIMESTAMP_MIN
    else:
        # can't compare naive and aware (time zone) datetimes, need to convert first
        start_date = handle_date(start_date)
        if not date_within_range(start_date):
            start_date = TIMESTAMP_MIN
        print (start_date)

    if not end_date:
        end_date = TIMESTAMP_MAX
    else:
        # can't compare naive and aware (time zone) datetimes, need to convert first
        end_date = handle_date(end_date)
        if not date_within_range(end_date):
            end_date = TIMESTAMP_MAX
        print(end_date)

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
        # TODO: convert result datetimes back to input time zone
    return __convert_sequence_to_python_types(result)

