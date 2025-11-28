# iX Tag Mapping for OPC UA Production Simulator

This document maps the iX Developer tag configuration to the OPC UA nodes
exposed by the production simulator.

The simulator creates **string NodeIds** of the form:

```text
Machine1.<Group>.<TagName>
```

where `<Group>` is one of:

- `Production`
- `Axes`
- `Winding`
- `Sensors`
- `Recipe`
- `Alarms`
- `System`

In iX, the **Controller address** should be entered as:

```text
*NS2:String:Machine1.<Group>.<TagName>
```

assuming the simulator namespace index is `2`.  
If iX shows another namespace index (for example `NS3`) when you browse
the server once, replace `NS2` with that value everywhere.

The **Tag name** column in iX can follow your existing convention,
for example: `SimulatorController_SimulatedDataManufacturing_<TagName>`.

---

## Production group (Objects/Machine1/Production)

| iX Tag name suffix | Tag data type | Controller data type | Controller address example                                 |
|--------------------|--------------:|----------------------|------------------------------------------------------------|
| MachineRunning     | BOOL          | Boolean              | `*NS2:String:Machine1.Production.MachineRunning`           |
| MasterProdPhaseError | INT16       | Int16                | `*NS2:String:Machine1.Production.MasterProdPhaseError`     |
| BagCount           | INT16         | Int16                | `*NS2:String:Machine1.Production.BagCount`                 |
| BagsPerRoll        | INT16         | Int16                | `*NS2:String:Machine1.Production.BagsPerRoll`              |
| AxisMaster         | INT16         | Int16                | `*NS2:String:Machine1.Production.AxisMaster`               |
| ProductRegMode     | INT16         | Int16                | `*NS2:String:Machine1.Production.ProductRegMode`           |
| DualMode           | BOOL          | Boolean              | `*NS2:String:Machine1.Production.DualMode`                 |
| LayOn              | BOOL          | Boolean              | `*NS2:String:Machine1.Production.LayOn`                    |
| SpeedOffset        | DOUBLE        | Double               | `*NS2:String:Machine1.Production.SpeedOffset`              |

---

## Axes group (Objects/Machine1/Axes)

| iX Tag name suffix   | Tag data type | Controller data type | Controller address example                                |
|----------------------|--------------:|----------------------|-----------------------------------------------------------|
| AxisInfeedNipLeft    | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisInfeedNipLeft`             |
| AxisInfeedNipRight   | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisInfeedNipRight`            |
| AxisInfeedNip        | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisInfeedNip`                 |
| AxisSeparationNip    | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisSeparationNip`             |
| AxisWindingBeltLeft  | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisWindingBeltLeft`           |
| AxisWindingBeltRight | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisWindingBeltRight`          |
| AxisWindingBelt      | DOUBLE        | Double               | `*NS2:String:Machine1.Axes.AxisWindingBelt`               |

---

## Winding group (Objects/Machine1/Winding)

| iX Tag name suffix | Tag data type | Controller data type | Controller address example                                |
|--------------------|--------------:|----------------------|-----------------------------------------------------------|
| OnRollPosMM        | DOUBLE        | Double               | `*NS2:String:Machine1.Winding.OnRollPosMM`                |
| OnRollPosMMs       | DOUBLE        | Double               | `*NS2:String:Machine1.Winding.OnRollPosMMs`               |
| ChuckSpeedRPM      | DOUBLE        | Double               | `*NS2:String:Machine1.Winding.ChuckSpeedRPM`              |
| ChuckSpeedMMs      | DOUBLE        | Double               | `*NS2:String:Machine1.Winding.ChuckSpeedMMs`              |

---

## Sensors group (Objects/Machine1/Sensors)

| iX Tag name suffix | Tag data type | Controller data type | Controller address example                                |
|--------------------|--------------:|----------------------|-----------------------------------------------------------|
| Web1               | INT32         | Int32                | `*NS2:String:Machine1.Sensors.Web1`                       |
| Web2               | INT32         | Int32                | `*NS2:String:Machine1.Sensors.Web2`                       |
| DiffBetwLanes      | INT16         | Int16                | `*NS2:String:Machine1.Sensors.DiffBetwLanes`              |
| MissingRegMarks    | INT16         | Int16                | `*NS2:String:Machine1.Sensors.MissingRegMarks`            |
| IonizationStatus   | INT16         | Int16                | `*NS2:String:Machine1.Sensors.IonizationStatus`           |
| SparkSensitivity   | INT16         | Int16                | `*NS2:String:Machine1.Sensors.SparkSensitivity`           |
| GuideBelts         | INT16         | Int16                | `*NS2:String:Machine1.Sensors.GuideBelts`                 |

---

## Recipe group (Objects/Machine1/Recipe)

| iX Tag name suffix | Tag data type | Controller data type | Controller address example                                |
|--------------------|--------------:|----------------------|-----------------------------------------------------------|
| TapeLength         | DOUBLE        | Double               | `*NS2:String:Machine1.Recipe.TapeLength`                  |
| WaitOffset         | DOUBLE        | Double               | `*NS2:String:Machine1.Recipe.WaitOffset`                  |
| PrepareTapeMs      | DOUBLE        | Double               | `*NS2:String:Machine1.Recipe.PrepareTapeMs`               |

---

## Alarms group (Objects/Machine1/Alarms)

| iX Tag name suffix     | Tag data type | Controller data type | Controller address example                                |
|------------------------|--------------:|----------------------|-----------------------------------------------------------|
| AlarmsActive           | BOOL          | Boolean              | `*NS2:String:Machine1.Alarms.AlarmsActive`                |
| AlarmsUnacknowledged   | BOOL          | Boolean              | `*NS2:String:Machine1.Alarms.AlarmsUnacknowledged`        |

---

## Anomalies group (Objects/Machine1/Anomalies)

| iX Tag name suffix | Tag data type | Controller data type | Controller address example                                |
|--------------------|--------------:|----------------------|-----------------------------------------------------------|
| Active             | BOOL          | Boolean              | `*NS2:String:Machine1.Anomalies.Active`                   |
| Type               | STRING        | String               | `*NS2:String:Machine1.Anomalies.Type`                     |
| AffectedTag        | STRING        | String               | `*NS2:String:Machine1.Anomalies.AffectedTag`              |
| Severity           | INT16         | Int16                | `*NS2:String:Machine1.Anomalies.Severity`                 |
| Description        | STRING        | String               | `*NS2:String:Machine1.Anomalies.Description`              |
| ErrorCode          | INT16         | Int16                | `*NS2:String:Machine1.Anomalies.ErrorCode`                |

---

## System group (Objects/Machine1/System)

| iX Tag name suffix        | Tag data type | Controller data type | Controller address example                                |
|---------------------------|--------------:|----------------------|-----------------------------------------------------------|
| SystemTagCurrentScreenId  | INT16         | Int16                | `*NS2:String:Machine1.System.SystemTagCurrentScreenId`    |
| Notification              | INT16         | Int16                | `*NS2:String:Machine1.System.Notification`                |
| QrCodeTag                 | INT16         | Int16                | `*NS2:String:Machine1.System.QrCodeTag`                   |

---

## Using this table in iX Developer

For each manufacturing tag row in your OPC UA controller configuration:

1. Keep the existing **Tag name** (for example `SimulatorController_SimulatedDataManufacturing_BagCount`).
2. Set **Tag data type** to the value shown in the table above.
3. Set **Controller data type** to match (Boolean / Int16 / Int32 / Double).
4. Set **Controller address** to the corresponding `*NSx:String:...` value.

If you later add additional machines, the pattern is the same, for example:

```text
*NS2:String:Machine2.Production.MachineRunning
*NS2:String:Machine3.Sensors.Web1
```

as long as the simulator is configured to create `Machine2`, `Machine3`, and so on.
