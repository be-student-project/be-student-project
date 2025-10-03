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
    date      DATETIME      NOT NULL,
    value     DECIMAL(5, 2) NOT NULL,
    FOREIGN KEY (sensor_id) REFERENCES mock_data.mock_sensors (id)
);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:23:53.914173', 21.76);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:28:53.914173', 21.78);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:33:53.914173', 21.46);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:38:53.914173', 21.47);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:43:53.914173', 21.41);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:48:53.914173', 21.39);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:53:53.914173', 21.28);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T17:58:53.914173', 21.11);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:03:53.914173', 21.5);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:03:53.914173', 21.5);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:08:53.914173', 21.72);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:13:53.914173', 21.17);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:18:53.914173', 21.17);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:23:53.914173', 21.3);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:28:53.914173', 21.76);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:33:53.914173', 21.17);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:38:53.914173', 21.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:43:53.914173', 21.07);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:48:53.914173', 21.25);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:53:53.914173', 21.24);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T18:58:53.914173', 21.78);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T19:03:53.914173', 21.59);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T19:08:53.914173', 21.74);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T19:13:53.914173', 21.37);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (1, '2025-09-25T19:18:53.914173', 21.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:23:53.914173', 45.4);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:28:53.914173', 46.27);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:33:53.914173', 45.66);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:38:53.914173', 45.56);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:43:53.914173', 45.7);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:48:53.914173', 45.62);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:53:53.914173', 46.08);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T17:58:53.914173', 46.19);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:03:53.914173', 45.37);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:08:53.914173', 46.35);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:13:53.914173', 45.19);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:18:53.914173', 46.6);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:23:53.914173', 46.3);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:28:53.914173', 46.19);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:33:53.914173', 46.24);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:38:53.914173', 45.23);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:43:53.914173', 46.96);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:48:53.914173', 46.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:53:53.914173', 46.08);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T18:58:53.914173', 45.58);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T19:03:53.914173', 46.21);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T19:08:53.914173', 45.08);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T19:13:53.914173', 46.0);

INSERT INTO mock_data.mock_sensor_readings(sensor_id, date, value)
VALUES (2, '2025-09-25T19:18:53.914173', 45.79);
