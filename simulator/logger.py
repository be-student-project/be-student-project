"""
Offline historical dataset generator for the production machine simulation.

This module reuses MachineSimulator and DataLogger to generate a long,
multivariate time series without real-time sleeping. It is intended for
training and validation of LSTM-based anomaly detection models and for
LLM-driven analysis of historical behavior.

Unlike main.py, this utility does not rely on SimulationController and
does not wait between steps, enabling faster-than-real-time generation.
"""

import argparse
import os

from opcua import Server

from simulation import MachineSimulator
from logger import DataLogger


def create_offline_server(num_machines: int):
    """
    Create an OPC UA server and machine nodes for offline generation.

    The server is started to allow MachineSimulator to bind nodes,
    but the simulation is driven by a tight loop without sleeping.

    Parameters
    ----------
    num_machines : int
        Number of machines to create for the dataset.

    Returns
    -------
    server : opcua.Server
        The OPC UA server instance used to host the address space.
    machines : list[MachineSimulator]
        MachineSimulator instances that will be advanced offline.
    """
    server = Server()
    server.set_endpoint("opc.tcp://0.0.0.0:4840")
    server.set_server_name("OPC UA Offline Simulation Server")

    uri = "http://example.com/opcua/sim"
    idx = server.register_namespace(uri)

    objects = server.get_objects_node()
    machines = []

    for i in range(1, num_machines + 1):
        machine_node = objects.add_object(idx, f"Machine{i}")
        machine = MachineSimulator(machine_node, idx, name=f"Machine{i}")
        machines.append(machine)

    return server, machines


def run_offline_generation(
    equip: int, interval: float, steps: int, logfile: str
) -> None:
    """
    Generate a historical dataset by advancing the simulation without sleeps.

    Parameters
    ----------
    equip : int
        Number of machines to simulate.
    interval : float
        Simulation time step in seconds for each update.
    steps : int
        Number of simulation steps to perform.
    logfile : str
        Destination CSV path for the generated dataset.
    """
    server, machines = create_offline_server(equip)
    server.start()

    logger = DataLogger(logfile, machines)

    try:
        sim_time_s = 0.0
        dt = interval

        for _ in range(steps):
            for m in machines:
                m.update(dt, sim_time_s)
            logger.write_rows(sim_time_s, machines)
            sim_time_s += dt

    finally:
        logger.close()
        server.stop()


def main():
    """
    Parse arguments and run the offline historical dataset generator.

    Command line parameters:

    --equip:
        Number of simulated machines (default 1).
    --interval:
        Simulation step size in seconds (default 1.0).
    --steps:
        Number of simulation steps to run (default 3600).
    --logfile:
        Path to the CSV output file (required).
    """
    parser = argparse.ArgumentParser(
        description="Offline historical dataset generator for OPC UA simulation"
    )
    parser.add_argument(
        "--equip",
        type=int,
        default=int(os.getenv("EQUIP", "1")),
        help="Number of machines/equipment to simulate",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Simulation step interval in seconds",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=3600,
        help="Number of simulation steps to generate",
    )
    parser.add_argument(
        "--logfile",
        type=str,
        required=True,
        help="Destination CSV file for historical data",
    )

    args = parser.parse_args()

    run_offline_generation(
        equip=args.equip,
        interval=args.interval,
        steps=args.steps,
        logfile=args.logfile,
    )


if __name__ == "__main__":
    main()
