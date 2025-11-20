import argparse
import os
import time

from opcua import Server

from simulation import MachineSimulator, SimulationController
from logger import DataLogger


def create_server(num_machines: int):
    """
    Create and configure an OPC UA server instance and attach one or more
    machine simulator objects under the Objects folder.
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
    Entry point for the live OPC UA simulation server.

    This script starts the OPC UA server, creates one or more machine
    simulators, and runs a SimulationController loop that updates all tags
    at the requested interval. Optionally, it can log data to CSV.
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
