# Historical Dataset Schema

The simulator uses `DataLogger` to write a multivariate time series to CSV.
This document describes the schema so that downstream components
(LSTM anomaly detection, analytics jobs, LLM tools) can consume the data
consistently.

## CSV structure

- One row per machine per simulation step.
- Columns are the same for both live logging (`main.py`) and offline
  generation (`historical_generator.py`).

### Columns

| Column name                  | Type    | Description |
|-----------------------------|---------|-------------|
| `timestamp`                 | float   | Simulation time in seconds since start. |
| `machine`                   | int     | Machine index (1-based). |
| `MachineRunning`            | bool    | Run/stop command and status. |
| `MasterProdPhaseError`      | int     | Phase error code (0, 101, 102, 103, 201, 301, ...). |
| `BagsPerRoll`               | int     | Recipe: bags per roll. |
| `BagCount`                  | int     | Current bag count in the roll. |
| `AxisMaster`                | int     | Master axis speed reference (percent). |
| `ProductRegMode`            | int     | Product registration mode. |
| `DualMode`                  | int     | Dual lane flag (1 = dual, 0 = single). |
| `LayOn`                     | int     | Lay-on engagement flag (1 = engaged, 0 = off). |
| `SpeedOffset`               | float   | Speed offset in percent. |
| `Web1`                      | int     | Web counter / length lane 1. |
| `Web2`                      | int     | Web counter / length lane 2. |
| `DiffBetwLanes`             | int     | Difference between Web1 and Web2. |
| `AxisInfeedNipLeft`         | float   | Infeed nip left speed proxy. |
| `AxisInfeedNipRight`        | float   | Infeed nip right speed proxy. |
| `AxisInfeedNip`             | float   | Average infeed nip speed. |
| `AxisSeparationNip`         | float   | Separation nip speed proxy. |
| `AxisWindingBeltLeft`       | float   | Winding belt left speed. |
| `AxisWindingBeltRight`      | float   | Winding belt right speed. |
| `AxisWindingBelt`           | float   | Average winding belt speed. |
| `OnRollPosMM`               | float   | Roll position in mm. |
| `OnRollPosMMs`              | float   | Roll position speed in mm/s. |
| `ChuckSpeedRPM`             | float   | Chuck rotational speed in RPM. |
| `ChuckSpeedMMs`             | float   | Chuck surface speed in mm/s. |
| `MissingRegMarks`           | int     | Missing registration mark count. |
| `IonizationStatus`          | int     | Ionization status (0, 1, 2). |
| `SparkSensitivity`          | int     | Spark/ionization sensitivity. |
| `GuideBelts`                | int     | Guide belts setting. |
| `TapeLength`                | float   | Recipe tape length in mm. |
| `WaitOffset`                | float   | Timing/position offset in mm. |
| `PrepareTapeMs`             | float   | Tape preparation time in ms. |
| `AlarmsActive`              | bool    | At least one alarm active. |
| `AlarmsUnacknowledged`      | bool    | At least one alarm active and not acknowledged. |
| `SystemTagCurrentScreenId`  | int     | HMI screen ID. |
| `Notification`              | int     | Notification code (e.g. roll completed). |
| `QrCodeTag`                 | int     | QR/job identifier. |
| `AnomalyLabel`              | string  | `"normal"` or the active scenario name (`lane_drift`, `registration_issue`, `sensor_stuck`, `ion_fault`, `winder_slip`). |

## Usage patterns

### LSTM-based anomaly detection

- Inputs: Any subset of the numeric columns (e.g. all process and axis tags).
- Targets / labels:
  - `AnomalyLabel` for supervised training or evaluation.
  - `MasterProdPhaseError`, `AlarmsActive`, `AlarmsUnacknowledged` for event detection and severity.
- Typical approach:
  1. Train on primarily `"normal"` windows using a reconstruction or prediction model.
  2. Evaluate on windows that include scenario windows and use error spikes as anomaly scores.

### LLM-based querying and explanation

- Tools can filter by:
  - Time window (`timestamp` range).
  - Machine index (`machine`).
  - Anomaly presence (`AnomalyLabel != "normal"` or `MasterProdPhaseError != 0`).  
- Combine with `docs/sim_tags.md` and `docs/anomalies.md` to produce natural language summaries that reference specific tags, trends and codes.

## Extensibility

- Additional tags can be added to `MachineSimulator.get_state_snapshot` and mirrored here.
- For database storage, the same schema can be translated into a table definition (e.g. in PostgreSQL or TimescaleDB) with `timestamp` + `machine` as primary key.
