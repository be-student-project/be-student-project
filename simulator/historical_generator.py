import argparse
import os

from opcua import Server

from simulation import MachineSimulator
from logger import DataLogger


def create_offline_server(num_machines: int, testing_mode: bool = False):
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

    base_name = os.getenv("OPCUA_EQUIPMENT_COUNT", "Machine")

    for i in range(1, num_machines + 1):
        name = f"{base_name}{i}"
        machine_node = objects.add_object(idx, name)
        machine = MachineSimulator(machine_node, idx, name=name, testing_mode=testing_mode)
        machines.append(machine)

    return server, machines


def apply_run_schedule(machines, sim_time_s: float) -> None:
    """
    Apply a simple automatic run/stop schedule for offline generation.

    Each machine follows a repeated cycle so that the dataset contains
    realistic transitions between stopped and running states without any
    external HMI interaction.

    Example pattern (per machine):
      - Cycle length: 1800 s (30 minutes)
      - Run phase:    1500 s (25 minutes)
      - Stop phase:    300 s (5 minutes)

    Machines are phase-shifted slightly so their cycles do not align
    perfectly in time.
    """
    cycle_length = 1800.0
    run_phase = 1500.0

    for index, machine in enumerate(machines, start=1):
        phase_shift = float(index - 1) * 60.0
        position_in_cycle = (sim_time_s + phase_shift) % cycle_length
        should_run = position_in_cycle < run_phase

        try:
            machine.machine_running.set_value(bool(should_run))
        except Exception:
            continue


def main():
    """
    Entry point for the offline historical dataset generator.

    Runs the machine simulators for a fixed number of steps without any
    real-time sleeping, and writes all rows to a CSV file via DataLogger.

    MachineRunning is driven automatically according to a simple schedule
    so that the dataset contains realistic running periods, stops, and
    anomaly scenarios triggered by the MachineSimulator logic.
    """
    parser = argparse.ArgumentParser(
        description="Offline historical dataset generator for OPC UA simulation"
    )
    parser.add_argument(
        "--equip",
        type=int,
        default=int(os.getenv("OPCUA_EQUIPMENT_COUNT", "3")),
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
    parser.add_argument(
        "--scenario-rate-per-hour",
        type=float,
        default=float(os.getenv("HIST_SCENARIO_RATE_PER_HOUR", "2.0")),
        help="Approximate anomaly scenarios per hour and machine",
    )

    parser.add_argument(
        "--mode",
        choices=["demo", "training"],
        default="training",
        help="demo = high anomaly frequency, training = realistic anomalies (default)",
    )

    args = parser.parse_args()

    num_machines = args.equip
    interval = args.interval
    steps = args.steps
    logfile = args.logfile

    logfile = args.logfile

    testing_mode = (args.mode == "demo")

    server, machines = create_offline_server(num_machines, testing_mode=testing_mode)

    scenario_rate = float(args.scenario_rate_per_hour)
    for m in machines:
        m.scenario_base_rate_per_hour = scenario_rate
        m.scenario_prob_per_sec = scenario_rate / 3600.0

    logger = DataLogger(logfile, machines)

    try:
        server.start()
        print(
            f"Offline historical generation started: machines={num_machines}, "
            f"base_name={os.getenv('OPCUA_EQUIPMENT_NAME', 'Machine')}, "
            f"interval={interval}, steps={steps}, logfile={logfile}"
        )

        sim_time_s = 0.0
        dt = interval

        for _ in range(steps):
            apply_run_schedule(machines, sim_time_s)

            for machine in machines:
                machine.update(dt, sim_time_s)

            logger.write_rows(sim_time_s, machines)
            sim_time_s += dt

        print("Historical dataset generation completed.")

    finally:
        logger.close()
        server.stop()


if __name__ == "__main__":
    main()
