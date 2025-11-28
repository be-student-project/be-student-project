# Tag Reference: OPC UA Production Machine Simulator

This document describes all OPC UA tags exposed by the simulator for each `MachineN`
node. The OPC UA path is:

```text
Objects/MachineN/<Group>/<TagName>
```

where `N` is the machine index starting at 1.

All tags listed here are created for each machine and are available both in the
live server (`main.py`) and in offline generation (`historical_generator.py`).

## Legend

- **Type**: OPC UA built-in data type.
- **Group**: Sub-object under `MachineN` (Production, Axes, Winding, Sensors, Recipe, Alarms, System).
- **Role**: Intended semantic meaning and relationships.

---

## Production group

Path prefix: `Objects/MachineN/Production`

| Tag name             | Type     | Role |
|----------------------|----------|------|
| `MachineRunning`     | Boolean  | Main run/stop command and status. When `True`, the machine transitions through STARTING → RUNNING and speeds ramp up. When `False`, the machine decelerates and eventually enters STOPPED. |
| `MasterProdPhaseError` | Int16  | Current production phase error / fault code. `0` means no active phase error. Values in the `1xx`, `2xx`, `3xx` ranges represent specific anomaly categories (see `docs/anomalies.md`). |
| `BagCount`           | Int16    | Number of bags produced in the current roll. Increments based on web movement and resets when it reaches `BagsPerRoll`. |
| `BagsPerRoll`        | Int16    | Recipe parameter: number of bags to produce per finished roll. Used to reset `BagCount` and increment the internal roll counter. |
| `AxisMaster`         | Int16    | Master axis speed reference in percent. Derived from the internal `master_speed_pct` and used as a reference for other axes. |
| `ProductRegMode`     | Int16    | Product registration mode (e.g. 0=Off, 1=Auto, 2=On). Currently affects behaviour mostly via documentation and future extensions. |
| `DualMode`           | Boolean  | When `True`, both lanes are active (Web1/Web2, infeed left/right). When `False`, only left side is active and `Web2` is held at 0. |
| `LayOn`              | Boolean  | Lay-on safety / engagement flag. When `False`, maximum speed is limited and certain anomalies become more likely. |
| `SpeedOffset`        | Double   | Fine-tuning offset applied to line speed in percent. Positive values increase effective speed, negative values decrease it. |

---

## Axes group

Path prefix: `Objects/MachineN/Axes`

| Tag name               | Type   | Role |
|------------------------|--------|------|
| `AxisInfeedNipLeft`    | Double | Infeed nip left speed proxy. Follows line speed with small random variations. In dual mode, lane 1. |
| `AxisInfeedNipRight`   | Double | Infeed nip right speed proxy. Follows line speed with slight offset versus left. In dual mode, lane 2; 0 when `DualMode` is `False`. |
| `AxisInfeedNip`        | Double | Average infeed nip speed. In dual mode, the mean of left and right; in single-lane mode, equal to left. |
| `AxisSeparationNip`    | Double | Separation nip speed proxy. Slightly ahead of master speed and used to represent separation/registration nips. |
| `AxisWindingBeltLeft`  | Double | Left winding belt speed. Percentage of master speed with small noise. |
| `AxisWindingBeltRight` | Double | Right winding belt speed. Slightly different scaling to create small asymmetry. |
| `AxisWindingBelt`      | Double | Average winding belt speed. |

These axes form the main mechanical motion layer; they are strongly correlated to `AxisMaster` and to each other.

---

## Winding group

Path prefix: `Objects/MachineN/Winding`

| Tag name         | Type   | Role |
|------------------|--------|------|
| `OnRollPosMM`    | Double | Accumulated roll position in millimeters. Increases with web length; resets to 0 when a roll is completed. |
| `OnRollPosMMs`   | Double | Roll position speed in mm/s. During normal running, this is aligned with `ChuckSpeedMMs` and the effective line speed. |
| `ChuckSpeedRPM`  | Double | Chuck rotational speed in RPM. Derived from line speed and an effective roll diameter model. |
| `ChuckSpeedMMs`  | Double | Chuck surface speed in mm/s. Closely correlated to `OnRollPosMMs`. |

In the `winder_slip` anomaly scenario, `OnRollPosMMs` deviates significantly from `ChuckSpeedMMs`, simulating slip/tension loss.

---

## Sensors group

Path prefix: `Objects/MachineN/Sensors`

| Tag name           | Type   | Role |
|--------------------|--------|------|
| `Web1`             | Int32  | Web length / encoder count for lane 1. Increments based on infeed left speed and time. |
| `Web2`             | Int32  | Web length / encoder count for lane 2. Mirrors Web1 in dual mode with small noise; held at 0 in single-lane mode. |
| `DiffBetwLanes`    | Int16  | Difference between `Web1` and `Web2`. Normally small; large absolute values indicate lane drift or sensor issues. |
| `MissingRegMarks`  | Int16  | Count of missing registration marks. Slowly increases in certain scenarios and can trigger quality-related alarms. |
| `IonizationStatus` | Int16  | Ionization/static control status. `0`=off, `1`=ok, `2`=fault. |
| `SparkSensitivity` | Int16  | Sensitivity setting for spark/static detection (0–100). Currently maintained at a constant nominal value by the simulator. |
| `GuideBelts`       | Int16  | Guide belt setting or status flag. Currently static but can be used as a mode parameter. |

Correlation rules:

- During normal RUNNING, `Web1` and `Web2` move together in dual mode, and `DiffBetwLanes` hovers near zero.
- In `lane_drift`, Web2 runs slightly faster, driving `DiffBetwLanes` away from zero until an alarm is triggered.
- In `sensor_stuck`, `Web1` is held constant while `Web2` continues to move, also causing large `DiffBetwLanes`.

---

## Recipe group

Path prefix: `Objects/MachineN/Recipe`

| Tag name        | Type   | Role |
|-----------------|--------|------|
| `TapeLength`    | Double | Tape/segment length in mm. Used as a recipe parameter; currently does not change core dynamics. |
| `WaitOffset`    | Double | Timing/position offset for production sequence, in mm. Reserved for future integration. |
| `PrepareTapeMs` | Double | Time to prepare tape in milliseconds. Reserved for future timing logic. |

These values are kept stable and primarily serve as recipe/configuration parameters for HMI visualization and future extensions.

---

## Alarms group

Path prefix: `Objects/MachineN/Alarms`

| Tag name               | Type    | Role |
|------------------------|---------|------|
| `AlarmsActive`         | Boolean | Indicates that at least one alarm condition is active. Set whenever the machine enters `ERROR` state. |
| `AlarmsUnacknowledged` | Boolean | Indicates that active alarms have not been acknowledged. Cleared only after conditions return to normal and the machine has stopped. |

These flags are synchronized with `ProductionState.ERROR` and the `MasterProdPhaseError` code.

---

## Anomalies group

Path prefix: `Objects/MachineN/Anomalies`

| Tag name       | Type    | Role |
|----------------|---------|------|
| `Active`       | Boolean | Indicates that an anomaly is currently active. Set to `True` when a scenario starts, `False` when it ends. |
| `Type`         | String  | Type of the active anomaly scenario: `lane_drift`, `registration_issue`, `sensor_stuck`, `ion_fault`, `winder_slip`, or empty string when no anomaly is active. |
| `AffectedTag`  | String  | The primary tag affected by the anomaly (e.g., `DiffBetwLanes`, `Web1`, `MissingRegMarks`, `IonizationStatus`, `ChuckSpeedMMs`). |
| `Severity`     | Int16   | Severity level: `0`=none, `1`=low, `2`=medium, `3`=high. Determines alarm priority in HMI. |
| `Description`  | String  | Human-readable description of the anomaly for display in alarm viewers. |
| `ErrorCode`    | Int16   | Numeric error code matching `MasterProdPhaseError` values (101, 102, 103, 201, 301). |

**Anomaly severity mapping:**
- `lane_drift`: Severity 2 (medium) - affects `DiffBetwLanes`, error code 101
- `registration_issue`: Severity 2 (medium) - affects `MissingRegMarks`, error code 102
- `sensor_stuck`: Severity 3 (high) - affects `Web1`, error code 103
- `ion_fault`: Severity 3 (high) - affects `IonizationStatus`, error code 201
- `winder_slip`: Severity 3 (high) - affects `ChuckSpeedMMs`, error code 301

These tags are designed for integration with iX Developer Alarm Server and Alarm Viewer components.

---

## System group

Path prefix: `Objects/MachineN/System`

| Tag name                  | Type   | Role |
|---------------------------|--------|------|
| `SystemTagCurrentScreenId`| Int16  | Current HMI screen ID. The simulator sets this to a fixed value (1) but it can be extended to reflect UI navigation. |
| `Notification`            | Int16  | Generic notification code. The simulator pulses this to `1` whenever a roll is completed. |
| `QrCodeTag`               | Int16  | QR/job code identifier. Updated periodically based on internal roll counter (e.g. 100 + roll index). |

---

## Notes for HMI integration

- WebIQ / iX should browse the OPC UA server and bind tags from `Objects/Machine1/...` (or other machines as needed).
- Numeric widgets should be bound to numeric types (`Int16`, `Int32`, `Double`); boolean widgets should be bound to Boolean tags (`MachineRunning`, `AlarmsActive`, `AlarmsUnacknowledged`, `DualMode`, `LayOn`).
- `DiffBetwLanes`, `Web1`, `Web2`, `OnRollPosMM`, and `ChuckSpeed*` are ideal candidates for trend displays and anomaly visualization.
