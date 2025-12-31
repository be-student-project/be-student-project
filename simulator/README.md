# OPC UA Production Machine Simulator

This directory contains a self-contained OPC UA simulation server for a converting/rewinding production machine.

It is designed to:
- Drive the HMI demo with realistic, coherent tag values.
- Produce multivariate time-series data for LSTM-based anomaly detection.
- Provide a stable, explainable signal space for an LLM-based assistant.

The simulator exposes an OPC UA address space with one or more `MachineN` objects, each containing a set of variables that match the HMI tag list (machine status, web counters, axes, winding, quality, alarms, recipe).

## File Structure

- `main.py`: Entry point for the live OPC UA simulator. Starts an OPC UA server, instantiates one or more machines, runs the simulation loop, and optionally logs data to CSV.
- `simulation.py`: Core simulation logic, including `ProductionState` enum, `MachineSimulator` class, and `SimulationController`.
- `logger.py`: Simple CSV logger (`DataLogger`) that records snapshots from machines at each simulation step.
- `historical_generator.py`: Offline dataset generator. Uses the same `MachineSimulator` logic but runs in a tight loop to generate historical data.
- `Dockerfile`: Builds a minimal Python image and runs `main.py` by default.
- `sim_tags.md`: Definitions of simulated tags.
- `anomalies.md`: Description of anomaly scenarios.
- `dataset_schema.md`: Schema of the generated dataset.

## Live Simulator Usage

### Local (without Docker)

```bash
cd simulator
pip install opcua==0.98.13
python main.py --equip 1 --interval 1.0
```

This starts the server on:
- Endpoint: `opc.tcp://0.0.0.0:4840`

### Command Line Options

- `--equip` (int): Number of machines to simulate (default: 1).
- `--interval` (float): Simulation step in seconds (default: 1.0).
- `--logfile` (str): Optional CSV file path for live logging.

## Historical Dataset Generator

The historical generator uses the same simulation model as the live server but does not sleep. It advances the simulation time counter in a tight loop and writes all rows to a CSV file.

### Usage

```bash
python historical_generator.py --equip 1 --interval 1.0 --steps 7200 --logfile data/sim_history_2h_1s.csv
```

## Docker Usage

The simulator is typically run via Docker Compose. See the root `docker-compose.yml` and `compose.sim.yml` for configuration details.
