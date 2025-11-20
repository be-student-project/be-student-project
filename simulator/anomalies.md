# Anomaly Scenarios and Error Codes

The simulator injects deterministic anomaly scenarios over the simulation
timeline. Each scenario:

- Has a defined time window in **simulation seconds**.
- Affects a set of tags in a way that breaks normal correlations.
- Sets a **MasterProdPhaseError** code.
- Is labeled via the `AnomalyLabel` column in the CSV logger.

This document describes those scenarios so that an LSTM-based anomaly
detector and an LLM assistant can interpret them consistently.

## Overview

All scenarios are scheduled in `MachineSimulator.scenario_events`:

```python
self.scenario_events = [
    ("lane_drift",        300.0,  900.0),   # 5–15 minutes
    ("registration_issue",1500.0, 1620.0),  # 25–27 minutes
    ("sensor_stuck",      2400.0, 2520.0),  # 40–42 minutes
    ("ion_fault",         3300.0, 3360.0),  # 55–56 minutes
    ("winder_slip",       4200.0, 4320.0),  # 70–72 minutes
]
```

With a simulation step of 1.0 s, these values can be interpreted directly
as seconds. With another step size, they are still consistent as the
absolute `sim_time_s` counter is used.

The `AnomalyLabel` field in the CSV is set to:

- `"normal"` outside all scenario windows.
- The scenario type string (`"lane_drift"`, `"registration_issue"`, etc.)
  while the scenario is active.

## Error code conventions

The simulator encodes error types in `MasterProdPhaseError` as follows:

- `0`   – No active phase error.
- `1xx` – Web alignment / registration issues.
- `2xx` – Ionization / static control issues.
- `3xx` – Mechanical / winding issues.

Concrete codes:

| Code | Category | Scenario             | Meaning |
|------|----------|---------------------|---------|
| 101  | 1xx      | `lane_drift`        | Lane synchronization lost due to gradual difference between left and right lanes. |
| 102  | 1xx      | `registration_issue`| Excessive missing registration marks accumulated. |
| 103  | 1xx      | `sensor_stuck`      | Web1 sensor stuck, causing erroneous lane difference. |
| 201  | 2xx      | `ion_fault`         | Ionization system fault, IonizationStatus set to 2. |
| 301  | 3xx      | `winder_slip`       | Winder slip or tension loss, `OnRollPosMMs` deviates from `ChuckSpeedMMs`. |

These codes are written to the `MasterProdPhaseError` tag when an anomaly
escalates into an error and the machine enters `ERROR` state.

## Scenario details

### 1. lane_drift (300–900 s)

**Intent:** Simulate gradual lane drift in dual-lane operation.

- Time window: `300 ≤ sim_time_s < 900` seconds.
- Affects: `AxisInfeedNipRight`, `Web2`, `DiffBetwLanes`.
- Behaviour:
  - Right infeed nip (`AxisInfeedNipRight`) is biased 2% faster than baseline.
  - `Web2` accumulates extra length relative to `Web1`.
  - `DiffBetwLanes = Web1 - Web2` drifts increasingly negative.
- Escalation:
  - When `|DiffBetwLanes| > diff_threshold_mm` (≈ 500 mm), the machine enters `ERROR`, `MasterProdPhaseError = 101`, and `AlarmsActive`, `AlarmsUnacknowledged` are set `True`.

**LLM storyline example:**

> Web2 gradually ran faster than Web1, so `DiffBetwLanes` drifted until it exceeded the lane mismatch threshold. At that point, `MasterProdPhaseError` changed to `101` and the machine entered ERROR state, triggering alarms and causing speed to ramp down.

---

### 2. registration_issue (1500–1620 s)

**Intent:** Simulate deteriorating print or mark detection quality.

- Time window: `1500 ≤ sim_time_s < 1620` seconds.
- Affects: `MissingRegMarks`.
- Behaviour:
  - `MissingRegMarks` increments more frequently (roughly 30% probability per step while running).
  - Represents missed registration marks on the web.
- Escalation:
  - When `MissingRegMarks` exceeds `missing_marks_threshold` (≈ 80), the machine sets `MasterProdPhaseError = 102`, moves to `ERROR`, and raises alarms.

**LLM storyline example:**

> During this period, the number of missing registration marks increased rapidly. Once `MissingRegMarks` crossed the configured limit, the system raised error code `102`, activated alarms, and stopped the machine to protect product quality.

---

### 3. sensor_stuck (2400–2520 s)

**Intent:** Simulate a stuck or frozen sensor on Web1.

- Time window: `2400 ≤ sim_time_s < 2520` seconds.
- Affects: `Web1`, `DiffBetwLanes`.
- Behaviour:
  - `Web1` is held constant at its last value, while `Web2` continues to move normally.
  - `DiffBetwLanes = Web1 - Web2` drifts strongly negative as only Web2 increases.
- Escalation:
  - When `|DiffBetwLanes|` exceeds `diff_threshold_mm`, the machine sets `MasterProdPhaseError = 103` and enters `ERROR` state with alarms active.

**LLM storyline example:**

> The Web1 sensor stopped updating while Web2 continued to increase. The controller interpreted this growing discrepancy as a lane mismatch (even though the mechanical motion was normal), leading to error code `103` and an alarm.

---

### 4. ion_fault (3300–3360 s)

**Intent:** Simulate a failure in the ionization/static control system.

- Time window: `3300 ≤ sim_time_s < 3360` seconds.
- Affects: `IonizationStatus`, `MasterProdPhaseError`.
- Behaviour:
  - `IonizationStatus` is forced to `2` (fault).
  - Strongly suggests static buildup or hardware fault in the ionization bar.
- Escalation:
  - Immediately sets `MasterProdPhaseError = 201`, enters `ERROR` state, and activates alarms.

**LLM storyline example:**

> The ionization system reported a fault (`IonizationStatus = 2`), which is mapped to error code `201`. To avoid static-related safety risks, the system raised alarms and stopped the machine.

---

### 5. winder_slip (4200–4320 s)

**Intent:** Simulate slip between the chuck and the roll, or a tension loss issue.

- Time window: `4200 ≤ sim_time_s < 4320` seconds.
- Affects: `OnRollPosMMs`, `OnRollPosMM`, `ChuckSpeedMMs`.
- Behaviour:
  - `ChuckSpeedMMs` continues to reflect the nominal line speed.
  - `OnRollPosMMs` is artificially reduced to about 40% of `ChuckSpeedMMs`.
  - `OnRollPosMM` grows more slowly than it should.
- Escalation:
  - When the difference between `OnRollPosMMs` and `ChuckSpeedMMs` exceeds a fixed fraction of the nominal line speed, `MasterProdPhaseError = 301` and the machine enters `ERROR` state with alarms.

**LLM storyline example:**

> The chuck surface speed stayed high while the roll position speed dropped to around 40%. This mismatch indicated winder slip or tension loss. The controller responded with error code `301` and stopped the machine to prevent material damage.

---

## Using anomalies in models

### For LSTM-E anomaly detection

- Train on primarily `"normal"` segments and validate on sequences that include one or more scenario windows.
- All signals in the CSV are available as input features; `AnomalyLabel` and `MasterProdPhaseError` can be used as target labels or evaluation signals.

### For LLM-based explanation

- Use `AnomalyLabel` and `MasterProdPhaseError` to quickly identify the type and time window of the anomaly.
- Inspect key tags for each scenario:
  - `lane_drift`: `Web1`, `Web2`, `DiffBetwLanes`, `AxisInfeed*`, alarms.
  - `registration_issue`: `MissingRegMarks`, alarms.
  - `sensor_stuck`: `Web1`, `Web2`, `DiffBetwLanes`, alarms.
  - `ion_fault`: `IonizationStatus`, alarms.
  - `winder_slip`: `OnRollPosMMs`, `OnRollPosMM`, `ChuckSpeedMMs`, alarms.
- Build narrative explanations that connect the underlying physical interpretation, the observed tag patterns, and the resulting alarms.
