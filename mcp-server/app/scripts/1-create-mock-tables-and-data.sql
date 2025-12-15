CREATE DATABASE IF NOT EXISTS mock_data;
USE mock_data;

DROP TABLE IF EXISTS mock_data.mock_sensors;

CREATE TABLE mock_data.mock_sensors
(
    id   INT PRIMARY KEY AUTO_INCREMENT,
    room INT          NOT NULL,
    name varchar(100) NOT NULL,
    unit varchar(10)  NOT NULL
);

INSERT INTO mock_data.mock_sensors(name, room, unit)
VALUES ('Room A Temperature', 1, '°C');

INSERT INTO mock_data.mock_sensors(name, room, unit)
VALUES ('Room A Humidity', 1, '%RH');

DROP TABLE IF EXISTS mock_data.mock_sensor_readings;

CREATE TABLE mock_data.mock_sensor_readings
(
    id        BIGINT PRIMARY KEY AUTO_INCREMENT,
    sensor_id INT           NOT NULL,
    date      TIMESTAMP     NOT NULL,
    value     DECIMAL(5, 2) NOT NULL,
    FOREIGN KEY (sensor_id) REFERENCES mock_data.mock_sensors (id)
);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:23:53', 21.76);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:28:53', 21.78);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:33:53', 21.46);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:38:53', 21.47);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:43:53', 21.41);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:48:53', 21.39);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:53:53', 21.28);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 17:58:53', 21.11);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:03:53', 21.5);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:03:53', 21.5);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:08:53', 21.72);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:13:53', 21.17);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:18:53', 21.17);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:23:53', 21.3);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:28:53', 21.76);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:33:53', 21.17);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:38:53', 21.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:43:53', 21.07);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:48:53', 21.25);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:53:53', 21.24);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 18:58:53', 21.78);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 19:03:53', 21.59);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 19:08:53', 21.74);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 19:13:53', 21.37);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25 19:18:53', 21.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:23:53', 45.4);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:28:53', 46.27);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:33:53', 45.66);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:38:53', 45.56);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:43:53', 45.7);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:48:53', 45.62);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:53:53', 46.08);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 17:58:53', 46.19);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:03:53', 45.37);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:08:53', 46.35);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:13:53', 45.19);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:18:53', 46.6);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:23:53', 46.3);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:28:53', 46.19);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:33:53', 46.24);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:38:53', 45.23);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:43:53', 46.96);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:48:53', 46.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:53:53', 46.08);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 18:58:53', 45.58);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 19:03:53', 46.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 19:08:53', 45.08);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 19:13:53', 46.0);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25 19:18:53', 45.79);
