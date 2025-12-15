import argparse
import logging
import sys
import time
import os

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
    endpoint: str = "opc.tcp://0.0.0.0:4840",
    uri: str = "http://beijer/sim",
    num_machines: int = 3,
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

    machine_sims = []
    for i in range(1, num_machines + 1):
        m_node = machines_folder.add_object(idx, f"Machine{i}")
        sim = MachineSimulator(m_node, idx, name=f"Machine{i}")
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
        default=3,
        help="Number of machine nodes to simulate",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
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
    args = parser.parse_args()

    configure_logging(args.verbose)
    log = logging.getLogger("simulator")

    server, machine_sims, ns_idx = create_server(
        endpoint=args.endpoint, num_machines=args.equip
    )

    server.start()
    log.info(
        "OPC UA simulation server started with %d machine(s) at %s (ns index=%d)",
        len(machine_sims),
        args.endpoint,
        ns_idx,
    )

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
