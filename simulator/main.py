import argparse
import logging
import sys
import time
import os
from typing import List

from opcua import Server

from simulation import MachineSimulator, SimulationController


def configure_logging(verbosity: int = 0) -> None:
    """
    Configure application and library logging suitable for running inside Docker.
    """
    level = logging.INFO
    if verbosity >= 1:
        level = logging.DEBUG

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )

    logging.getLogger("opcua.server.address_space").setLevel(logging.ERROR)
    logging.getLogger("opcua").setLevel(logging.WARNING)

    logging.getLogger("simulator").info(
        "Logging configured (level=%s)", logging.getLevelName(level)
    )


def create_server(
    machine_names: List[str],
    endpoint: str = "opc.tcp://0.0.0.0:4840",
    uri: str = "http://beijer/sim",
    testing_mode: bool = True
):
    """
    Create and configure the OPC UA server instance with a custom namespace
    for the simulated machines and a Machines folder containing MachineN
    objects.
    """
    server = Server()
    server.set_endpoint(endpoint)
    server.set_server_name("Beijer Production Simulator")

    idx = server.register_namespace(uri)

    objects = server.get_objects_node()
    machines_folder = objects.add_folder(idx, "Machines")

    logging.getLogger("simulator").info(f"Initializing {len(machine_names)} machines: {machine_names}")

    machine_sims = []
    for name in machine_names:
        m_node = machines_folder.add_object(idx, name)
        sim = MachineSimulator(m_node, idx, name=name, testing_mode=testing_mode)
        machine_sims.append(sim)

    if os.getenv("SIM_AUTO_RUN", "1").lower() in ("1", "true", "yes", "on"):
        for m in machine_sims:
            m.machine_running.set_value(True)

    return server, machine_sims, idx

def main() -> None:
    """
    Entry point for the OPC UA production simulator. Parses command line
    arguments, starts the OPC UA server and the simulation loop, and keeps
    the process alive until interrupted.
    """
    parser = argparse.ArgumentParser(description="OPC UA Production Simulator")
    parser.add_argument(
        "--equip",
        type=int,
        default=int(os.getenv("OPCUA_EQUIPMENT_COUNT", "1")),
        help="Number of machine nodes to simulate",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=os.getenv("OPCUA_POLL_INTERVAL", 1.0),
        help="Simulation update interval in seconds",
    )
    parser.add_argument(
        "--endpoint",
        type=str,
        default="opc.tcp://0.0.0.0:4840",
        help="OPC UA endpoint URL",
    )
    parser.add_argument(
        "--status-interval",
        type=float,
        default=10.0,
        help="Status summary log interval in seconds (0 to disable)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Increase log verbosity (use -v for DEBUG)",
    )
    parser.add_argument(
        "--mode",
        choices=["demo", "training"],
        default="demo",
        help="demo = high anomaly frequency for HMI, training = realistic anomalies",
    )
    args = parser.parse_args()

    configure_logging(args.verbose)
    log = logging.getLogger("simulator")

    env_name = os.getenv("OPCUA_EQUIPMENT_NAME", "Machine")
    # generate names based on resolved count (CLI overrides Env)
    machine_names = [f"{env_name}{i}" for i in range(1, args.equip + 1)]

    # Map mode to testing_mode boolean
    testing_mode = (args.mode == "demo")

    server, machine_sims, ns_idx = create_server(
        endpoint=args.endpoint, machine_names=machine_names, testing_mode=testing_mode
    )

    server.start()
    log.info(f"Server started at {args.endpoint} with Namespace Index {ns_idx}")

    controller = SimulationController(
        machine_sims,
        interval=args.interval,
        logger=None,
        status_interval=args.status_interval,
    )
    controller.start()
    log.info(
        "Simulation loop running at interval %.2f s. Ctrl+C to stop.", args.interval
    )

    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        log.info("Received interrupt, shutting down...")
    finally:
        controller.stop()
        server.stop()
        log.info("Server stopped.")


if __name__ == "__main__":
    main()
