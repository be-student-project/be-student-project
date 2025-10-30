from opcua import Client
from typing import Dict, List
import time

# Minimal polling reader. You can switch to subscriptions using FreeOpcUa patterns later. :contentReference[oaicite:8]{index=8}

class OPCUAIngestor:
    def __init__(self, endpoint="opc.tcp://127.0.0.1:4840/freeopcua/server/", namespace_index=2):
        self.client = Client(endpoint)
        self.ns = namespace_index

    def connect(self):
        self.client.connect()

    def disconnect(self):
        self.client.disconnect()

    def read_equipment_snapshot(self, equipment_name: str, features: List[str]) -> Dict[str, float]:
        root = self.client.get_root_node()
        # Objects -> SimulatedData -> Equipment_N -> Variable
        sim_node = root.get_child(["0:Objects", f"{self.ns}:SimulatedData", f"{self.ns}:{equipment_name}"])
        values = {}
        for f in features:
            node = sim_node.get_child([f"{self.ns}:{f}"])
            values[f] = float(node.get_value())
        return values

if __name__ == "__main__":
    ing = OPCUAIngestor()
    ing.connect()
    try:
        while True:
            snap = ing.read_equipment_snapshot("Equipment_1", ["Temperature","Pressure","Torque","Humidity","Voltage","Watts"])
            print(snap)
            time.sleep(1.0)
    finally:
        ing.disconnect()
