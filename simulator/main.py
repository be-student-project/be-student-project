"""
Entry point for the OPC UA production machine simulation server.

This module starts an OPC UA server that exposes one or more simulated
machines with realistic production, axis, winding, quality and alarm tags.

The update loop is executed by SimulationController in a background thread.
An optional CSV logger can be enabled for historical data collection.
"""

import argparse
import os
import time

from opcua import Server

from simulation import MachineSimulator, SimulationController
from logger import DataLogger


def create_server(num_machines: int):
    """
    Create and configure the OPC UA server and per-machine simulators.

    Parameters
    ----------
    num_machines : int
        Number of simulated machines to instantiate under the Objects node.

    Returns
    -------
    server : opcua.Server
        The configured OPC UA server instance.
    machines : list[MachineSimulator]
        A list of MachineSimulator objects bound to nodes in the address space.
    """
    server = Server()
    server.set_endpoint("opc.tcp://0.0.0.0:4840")
    server.set_server_name("OPC UA Production Simulation Server")

    uri = "http://example.com/opcua/sim"
    idx = server.register_namespace(uri)

    objects = server.get_objects_node()
    machines = []

    for i in range(1, num_machines + 1):
        machine_node = objects.add_object(idx, f"Machine{i}")
        machine = MachineSimulator(machine_node, idx, name=f"Machine{i}")
        machines.append(machine)

    return server, machines


def main():
    """
    Parse command line arguments, create the OPC UA server, and start simulation.

    This function reads the number of machines and update interval either
    from command line arguments or environment variables, then:

    1. Creates the OPC UA server and address space.
    2. Optionally configures a CSV logger if a logfile is provided.
    3. Starts the simulation controller.
    4. Keeps the main thread alive until interrupted.
    """
    parser = argparse.ArgumentParser(
        description="OPC UA production machine simulation server"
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
        default=float(os.getenv("INTERVAL", "1.0")),
        help="Simulation update interval in seconds",
    )
    parser.add_argument(
        "--logfile",
        type=str,
        default=None,
        help="Optional CSV file path for historical logging",
    )

    args = parser.parse_args()

    num_machines = args.equip
    interval = args.interval

    server, machines = create_server(num_machines)

    logger = None
    if args.logfile:
        logger = DataLogger(args.logfile, machines)

    sim_controller = SimulationController(machines, interval=interval, logger=logger)

    try:
        server.start()
        print(
            f"OPC UA simulation server started with {num_machines} machine(s) "
            f"at opc.tcp://0.0.0.0:4840"
        )
        sim_controller.start()
        print(f"Simulation loop running at interval {interval} s. Ctrl+C to stop.")

        while True:
            time.sleep(1.0)

    except KeyboardInterrupt:
        print("\nReceived interrupt. Shutting down simulation...")

    finally:
        sim_controller.stop()
        if logger:
            logger.close()
        server.stop()
        print("Server stopped.")


if __name__ == "__main__":
    main()
