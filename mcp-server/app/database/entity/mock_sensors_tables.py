from sqlalchemy import Column, Integer, String, BigInteger, TIMESTAMP, DECIMAL, ForeignKey
from sqlalchemy.orm import DeclarativeBase

#Definierar egen basklass Base som ärver från DeclarativeBase, detta betyder då att MOckkSensors 
# och MockSensorReadings ärver från Base och därmed blir SQLAlchemy ORM-mappade klasser 
# alltså tabeller i databasen.
class Base(DeclarativeBase):
    pass

class MockSensors(Base):
    __tablename__ = 'mock_sensors'
    id = Column(Integer, primary_key=True, nullable=False)
    room = Column(Integer, nullable=False)
    name = Column(String(100), nullable=False)
    unit = Column(String(10), nullable=False)

class MockSensorReadings(Base):
    __tablename__ = 'mock_sensor_readings'
    id = Column(BigInteger, primary_key=True, nullable=False)
    sensor_id = Column(Integer, ForeignKey(MockSensors.id), nullable=False)
    date = Column(TIMESTAMP, nullable=False)
    value = Column(DECIMAL(5,2), nullable=False)