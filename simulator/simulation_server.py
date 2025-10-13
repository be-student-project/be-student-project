# simulation_server.py
from opcua import Server

class SimulationServer:
    def __init__(self, num_equipment=3):
        """Initialize the OPC UA simulation server and address space."""
        self.server = Server()
        # Set endpoint (URL) where clients can connect
        self.server.set_endpoint("opc.tcp://0.0.0.0:4840/freeopcua/server/")
        self.server.set_server_name("Industrial Data Simulation Server")

        # Register a custom namespace for our data
        uri = "http://example.com/industrial/sim"
        self.namespace_idx = self.server.register_namespace(uri)

        # Get the Objects node (standard root for custom objects in OPC UA)
        objects_node = self.server.get_objects_node()

        # Create a top-level container for simulated data
        self.simulation_node = objects_node.add_object(self.namespace_idx, "SimulatedData")

        # Dictionary to hold references to variables for each equipment
        # Key: equipment name or index, Value: dict of variable name -> node
        self.equipment_data = {}

        # Create multiple equipment nodes, each with a set of variables
        for i in range(1, num_equipment + 1):
            equip_name = f"Equipment_{i}"
            # Add an object node for this equipment under SimulatedData
            equip_node = self.simulation_node.add_object(self.namespace_idx, equip_name)

            # Define initial baseline values for the variables of this equipment (floats)
            # We vary the baseline slightly per equipment to simulate differences
            base_temp = 20.0 + (i - 1) * 1.5     # e.g., 20.0°C, 21.5°C, 23.0°C for equipment 1,2,3
            base_pressure = 1.0 + (i - 1) * 0.1  # e.g., 1.0 bar, 1.1 bar, ...
            base_torque = 50.0 + (i - 1) * 5.0   # e.g., 50 Nm, 55 Nm, ...
            base_humidity = 30.0 + (i - 1) * 2.0 # e.g., 30%, 32%, ...
            base_light = 500.0 + (i - 1) * 50.0  # e.g., 500 lumens, 550, ...
            base_voltage = 220.0 + (i - 1) * 2.0 # e.g., 220 V, 222 V, ...
            base_watts = 1000.0 + (i - 1) * 100.0# e.g., 1000 W, 1100 W, ...

            # Add variable nodes under the equipment node with initial values
            temp_node = equip_node.add_variable(self.namespace_idx, "Temperature", base_temp)
            pressure_node = equip_node.add_variable(self.namespace_idx, "Pressure", base_pressure)
            torque_node = equip_node.add_variable(self.namespace_idx, "Torque", base_torque)
            humidity_node = equip_node.add_variable(self.namespace_idx, "Humidity", base_humidity)
            light_node = equip_node.add_variable(self.namespace_idx, "Light", base_light)
            voltage_node = equip_node.add_variable(self.namespace_idx, "Voltage", base_voltage)
            watts_node = equip_node.add_variable(self.namespace_idx, "Watts", base_watts)

            # (Optional) make variables writable if clients need to write to them (not required for read-only simulation)
            # temp_node.set_writable()
            # pressure_node.set_writable()
            # ... (and so on for other nodes if needed)

            # Store references in a dictionary for this equipment
            self.equipment_data[equip_name] = {
                "Temperature": temp_node,
                "Pressure": pressure_node,
                "Torque": torque_node,
                "Humidity": humidity_node,
                "Light": light_node,
                "Voltage": voltage_node,
                "Watts": watts_node
            }

    def start(self):
        """Start the OPC UA server (begin listening for client connections)."""
        # Start the OPC UA server (this will run in background, allowing simulation to proceed)
        self.server.start()
        print(f"OPC UA Server started at {self.server.endpoint.geturl()}")

    def stop(self):
        """Stop the OPC UA server."""
        try:
            self.server.stop()
            print("OPC UA Server stopped.")
        except Exception as e:
            print(f"Error stopping OPC UA server: {e}")
