# OPC UA Production Machine Simulator

This directory contains a self-contained OPC UA simulation server for a converting / rewinding production machine.
It is designed to:

- Drive the WebIQ / iX HMI demo with realistic, coherent tag values.
- Produce multivariate time-series data for LSTM-based anomaly detection.
- Provide a stable, explainable signal space for an LLM-based assistant.

The simulator exposes an OPC UA address space with one or more `MachineN` objects, each containing a set of
variables that match the HMI tag list (machine status, web counters, axes, winding, quality, alarms, recipe).

## File structure

```text
simulator/
  main.py
  simulation.py
  logger.py
  historical_generator.py
  Dockerfile
  docs/
    sim_tags.md
    anomalies.md
    dataset_schema.md
```

- `main.py`  
  Entry point for the **live OPC UA simulator**. Starts an OPC UA server, instantiates one or more machines,
  runs the simulation loop and (optionally) logs data to CSV.

- `simulation.py`  
  Core simulation logic. Contains:
    - `ProductionState`: enum for STOPPED / STARTING / RUNNING / STOPPING / ERROR.
    - `MachineSimulator`: creates the OPC UA nodes for one machine and updates them each step.
    - `SimulationController`: background loop that advances all machines and calls the logger.

- `logger.py`  
  Simple CSV logger (`DataLogger`) that records snapshots from machines at each simulation step. The schema is
  aligned with the tag list and anomaly labels.

- `historical_generator.py`  
  Offline dataset generator. Uses the same `MachineSimulator` logic as the live server, but runs in a tight loop
  without `sleep` to generate historical data faster than real time.

- `Dockerfile`  
  Builds a minimal Python image with `opcua==0.98.13` and runs `main.py` by default.

- `docs/`  
  Markdown documentation for tag definitions, anomaly scenarios, and dataset schema.

## Live simulator usage

### Local (without Docker)

```bash
cd simulator
pip install opcua==0.98.13
python main.py --equip 1 --interval 1.0
```

This starts the server on:

- Endpoint: `opc.tcp://0.0.0.0:4840`
- Namespace URI: `http://example.com/opcua/sim`

Objects hierarchy (for a single machine):

```text
Objects
  Machine1
    Production
    Axes
    Winding
    Sensors
    Recipe
    Alarms
    System
```

Each group contains the variables described in `docs/sim_tags.md`.  
WebIQ / iX should browse under `Objects/Machine1/...` and bind tags by name.

Command line options:

- `--equip` (int): number of machines to simulate (default: `EQUIP` env or `1`).
- `--interval` (float): simulation step in seconds (default: `INTERVAL` env or `1.0`).
- `--logfile` (str): optional CSV file path for live logging.

Example with live logging:

```bash
python main.py --equip 1 --interval 1.0 --logfile data/live_log.csv
```

## Historical dataset generator

The historical generator uses the same simulation model as the live server but does **not** sleep. It advances
the simulation time counter in a tight loop and writes all rows to a CSV file, making it suitable for building
large training datasets.

Example usage (local):

```bash
cd simulator
python historical_generator.py       --equip 1       --interval 1.0       --steps 7200       --logfile data/sim_history_2h_1s.csv
```

This will generate 2 hours of simulated time at 1 Hz for one machine.

Command line options:

- `--equip` (int): number of machines (`HIST_EQUIP` env or `1`).
- `--interval` (float): step size in seconds (`HIST_INTERVAL` env or `1.0`).
- `--steps` (int): number of steps (`HIST_STEPS` env or `7200`).
- `--logfile` (str): CSV file path (`HIST_LOGFILE` env or `sim_history.csv`).

## Docker usage

Example `docker-compose` fragment for the live simulator:

```yaml
services:
  opc-sim:
    env_file: "sim.env"
    build:
      context: ./simulator
      dockerfile: Dockerfile
    environment:
      EQUIP: ${EQUIP:-3}
      INTERVAL: ${INTERVAL:-1.0}
    ports:
      - "4840:4840"
    command:
      - "python"
      - "main.py"
      - "--equip"
      - "${EQUIP:-3}"
      - "--interval"
      - "${INTERVAL:-1.0}"
    networks: [iotmesh]
```

Example service for one-shot historical generation:

```yaml
  opc-sim-history:
    env_file: "sim.env"
    build:
      context: ./simulator
      dockerfile: Dockerfile
    environment:
      HIST_EQUIP: ${HIST_EQUIP:-1}
      HIST_INTERVAL: ${HIST_INTERVAL:-1.0}
      HIST_STEPS: ${HIST_STEPS:-7200}
      HIST_LOGFILE: ${HIST_LOGFILE:-/data/sim_history.csv}
    command:
      - "python"
      - "historical_generator.py"
      - "--equip"
      - "${HIST_EQUIP:-1}"
      - "--interval"
      - "${HIST_INTERVAL:-1.0}"
      - "--steps"
      - "${HIST_STEPS:-7200}"
      - "--logfile"
      - "${HIST_LOGFILE:-/data/sim_history.csv}"
    volumes:
      - "./data:/data"
    networks: [iotmesh]
    restart: "no"
```

Run live sim:

```bash
docker compose up -d opc-sim
```

Generate historical dataset:

```bash
HIST_EQUIP=1     HIST_INTERVAL=1.0     HIST_STEPS=7200     HIST_LOGFILE=/data/sim_history_2h_1s.csv     docker compose run --rm opc-sim-history
```

## Consistency for LSTM and LLM

- The CSV schema from `DataLogger` is fixed; column names match the OPC UA tag names.
- The `AnomalyLabel` column indicates which scenario is active (or `"normal"`).
- Error codes in `MasterProdPhaseError` are consistent across live and historical data.

This makes it straightforward to:

- Train an LSTM-E model on normal segments and evaluate on anomaly windows.
- Use an LLM (via MCP) to query both live and historical data and produce coherent, causal explanations.
