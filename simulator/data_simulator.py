# data_simulator.py
import threading
import time
import random

class DataSimulator:
    def __init__(self, equipment_data, update_interval=1.0):
        """
        Initialize the data simulator.
        :param equipment_data: Reference to SimulationServer.equipment_data (dict of equipment -> variables).
        :param update_interval: Time in seconds between updates.
        """
        self.equipment_data = equipment_data
        self.update_interval = update_interval
        self._stop_event = threading.Event()
        self.thread = None

    def _simulation_loop(self):
        """Internal method run in a thread: updates values periodically."""
        # While not signaled to stop
        while not self._stop_event.is_set():
            # Loop over each equipment and update its variables
            for equip_name, var_dict in self.equipment_data.items():
                # Temperature: small random fluctuation (e.g., ±0.5°C)
                temp_node = var_dict["Temperature"]
                current_temp = temp_node.get_value()
                # simulate a drift by adding a random delta
                new_temp = current_temp + random.uniform(-0.5, 0.5)
                # Optionally, clamp within some reasonable range (e.g., 0 to 100°C)
                new_temp = max(0.0, min(new_temp, 120.0))
                temp_node.set_value(round(new_temp, 2))  # round to 2 decimals

                # Pressure: small random fluctuation (±0.05)
                pressure_node = var_dict["Pressure"]
                current_pressure = pressure_node.get_value()
                new_pressure = current_pressure + random.uniform(-0.05, 0.05)
                new_pressure = max(0.0, min(new_pressure, 10.0))  # clamp 0 to 10 (e.g., 0-10 bar)
                pressure_node.set_value(round(new_pressure, 3))  # round to 3 decimals

                # Torque: random fluctuation (±2 Nm)
                torque_node = var_dict["Torque"]
                current_torque = torque_node.get_value()
                new_torque = current_torque + random.uniform(-2.0, 2.0)
                new_torque = max(0.0, min(new_torque, 500.0))  # clamp 0 to 500 Nm
                torque_node.set_value(round(new_torque, 1))  # one decimal

                # Humidity: small random fluctuation (±1%)
                humidity_node = var_dict["Humidity"]
                current_humidity = humidity_node.get_value()
                new_humidity = current_humidity + random.uniform(-1.0, 1.0)
                new_humidity = max(0.0, min(new_humidity, 100.0))  # 0 to 100%
                humidity_node.set_value(round(new_humidity, 1))

                # Light: fluctuate (±20 units)
                light_node = var_dict["Light"]
                current_light = light_node.get_value()
                # Light could be an ambient light sensor reading
                new_light = current_light + random.uniform(-20.0, 20.0)
                new_light = max(0.0, min(new_light, 10000.0))  # clamp to a range (e.g., 0-10000 lumens)
                light_node.set_value(int(new_light))  # integer or round as appropriate

                # Voltage: small fluctuation (±2 V)
                voltage_node = var_dict["Voltage"]
                current_voltage = voltage_node.get_value()
                new_voltage = current_voltage + random.uniform(-2.0, 2.0)
                new_voltage = max(0.0, min(new_voltage, 1000.0))  # clamp to realistic range if needed
                voltage_node.set_value(round(new_voltage, 2))

                # Watts: moderate fluctuation (±50 W)
                watts_node = var_dict["Watts"]
                current_watts = watts_node.get_value()
                # If needed, one could relate watts to voltage (and assume some current),
                # but here we'll just vary it independently.
                new_watts = current_watts + random.uniform(-50.0, 50.0)
                new_watts = max(0.0, min(new_watts, 100000.0))  # clamp to some max (e.g., 100 kW)
                watts_node.set_value(int(new_watts))  # using integer for watts

            # Sleep until next update cycle
            time.sleep(self.update_interval)

    def start(self):
        """Start the simulation thread."""
        if self.thread is None or not self.thread.is_alive():
            self._stop_event.clear()
            # Launch the background thread for simulation
            self.thread = threading.Thread(target=self._simulation_loop, name="DataSimulatorThread", daemon=True)
            self.thread.start()
            print(f"DataSimulator started (updating every {self.update_interval} second(s)).")

    def stop(self, timeout=5.0):
        """Signal the simulation thread to stop and wait for it."""
        self._stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=timeout)
            if self.thread.is_alive():
                print("Warning: Simulation thread did not terminate within timeout.")
            else:
                print("DataSimulator stopped.")
            self.thread = None
