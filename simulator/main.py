import argparse
import time
from simulation_server import SimulationServer
from data_simulator import DataSimulator
from manufacturing_simulator import ManufacturingSimulator

if __name__ == "__main__":
    # Parse command-line arguments for flexibility
    parser = argparse.ArgumentParser(description="Industrial Data Simulation Server")
    parser.add_argument("--equip", type=int, default=3, help="Number of equipment nodes to simulate")
    parser.add_argument("--interval", type=float, default=1.0, help="Update interval for data simulation (seconds)")
    args = parser.parse_args()

    num_equip = args.equip
    update_interval = args.interval

    # Initialize the OPC UA simulation server and data simulator
    simulation_server = SimulationServer(num_equipment=num_equip)
    data_simulator = DataSimulator(simulation_server.equipment_data, update_interval=update_interval)
    manufacturing_simulator = ManufacturingSimulator(simulation_server.manufacturing_data, update_interval=0.5)

    try:
        # Start the OPC UA server
        simulation_server.start()
        # Start the data simulation thread
        data_simulator.start()
        manufacturing_simulator.start()
        print(f"Simulation running with {num_equip} equipment(s) + manufacturing. Press Ctrl+C to stop.")
        # Keep the main thread alive to maintain the server
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        # Handle graceful shutdown on Ctrl+C
        print("\nReceived interrupt. Shutting down simulation...")
    finally:
        # Ensure resources are cleaned up
        data_simulator.stop()
        manufacturing_simulator.stop()
        simulation_server.stop()
