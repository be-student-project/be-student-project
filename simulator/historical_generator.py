import argparse
import os

from opcua import Server

from simulation import MachineSimulator
from logger import DataLogger


def create_offline_server(num_machines: int):
    """
    Create an OPC UA server instance for offline dataset generation.

    This server is not meant to be accessed by external clients; it is
    only used to host MachineSimulator instances so that the exact same
    logic and tag types are used as in the live server.
    """
    server = Server()
    server.set_endpoint("opc.tcp://0.0.0.0:0")
    server.set_server_name("OPC UA Production Simulation Server (offline)")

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
    Entry point for the offline historical dataset generator.

    Runs the machine simulators for a fixed number of steps without any
    real-time sleeping, and writes all rows to a CSV file via DataLogger.
    """
    parser = argparse.ArgumentParser(
        description="Offline historical dataset generator for OPC UA simulation"
    )
    parser.add_argument(
        "--equip",
        type=int,
        default=int(os.getenv("HIST_EQUIP", "1")),
        help="Number of machines/equipment to simulate",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.getenv("HIST_INTERVAL", "1.0")),
        help="Simulation time step in seconds",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=int(os.getenv("HIST_STEPS", "7200")),
        help="Number of simulation steps to generate",
    )
    parser.add_argument(
        "--logfile",
        type=str,
        default=os.getenv("HIST_LOGFILE", "sim_history.csv"),
        help="CSV file path for historical data",
    )

    args = parser.parse_args()

    num_machines = args.equip
    interval = args.interval
    steps = args.steps
    logfile = args.logfile

    server, machines = create_offline_server(num_machines)
    logger = DataLogger(logfile, machines)

    try:
        server.start()
        print(
            f"Offline historical generation started: machines={num_machines}, "
            f"interval={interval}, steps={steps}, logfile={logfile}"
        )

        sim_time_s = 0.0
        dt = interval
        for _ in range(steps):
            for m in machines:
                m.update(dt, sim_time_s)
            logger.write_rows(sim_time_s, machines)
            sim_time_s += dt

        print("Historical dataset generation completed.")

    finally:
        logger.close()
        server.stop()


if __name__ == "__main__":
    main()
