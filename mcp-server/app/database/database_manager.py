import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, Sequence, RowMapping, URL, select

from entity import mock_sensors_tables

load_dotenv("../../.env")

url_object = URL.create(
    drivername=os.getenv("DB_DRV"),
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PSW"),
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    database=os.getenv("DB_NAME")
)

# echo prints logs to the terminal
engine = create_engine(url_object, echo=True)

sensors = mock_sensors_tables.MockSensors
readings = mock_sensors_tables.MockSensorReadings

def __convert_sequence_to_python_types(sequence : Sequence[RowMapping]) -> list:
    l = [dict] * len(sequence)
    for i, r in enumerate(sequence):
        l[i] = dict(r)
    return l

def get_all_sensors() -> list:
    with engine.connect() as conn:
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
    with engine.connect() as conn:
        result = conn.execute(
            select(sensors).
            where(sensors.id == sensor_id)
        # mappings converts rows to "readable" format
        ).mappings().one()
    return dict(result)

#assert get_sensor(1).__class__ == dict

def get_sensor_readings(sensor_id : int) -> list:
    with engine.connect() as conn:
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



