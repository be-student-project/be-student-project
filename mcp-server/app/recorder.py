import time
import os
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Dict, Any, List
from opcua import Client

from database.database_manager import add_machine_table, add_machine_table_row

OPC_URL = os.getenv("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840")
POLL_INTERVAL = float(os.getenv("OPCUA_POLL_INTERVAL", "1.0"))
MACHINES = os.getenv("OPCUA_EQUIPMENT", "Machine1,Machine2,Machine3").split(",")
NAMESPACE_URI = "http://beijer/sim"
CONFIG_FILE = os.path.join(os.path.dirname(__file__), "machine_config.json")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
log = logging.getLogger("recorder")


class MachineRecorder:
    def __init__(self):
        self._stop_event = threading.Event()
        self._thread = None
        self.schema: Dict[str, Any] = {"timestamp": datetime}
        self.tag_map: List[Dict[str, Any]] = []
        self._load_config()

    def _load_config(self):
        """
        Load schema and tag mapping from shared JSON.
        """
        try:
            with open(CONFIG_FILE, "r") as f:
                config_list = json.load(f)

            type_map = {
                "int": int,
                "float": float,
                "bool": bool,
                "str": str
            }

            for item in config_list:
                name = item["name"]
                type_str = item["type"]

                self.schema[name] = type_map.get(type_str, str)

                self.tag_map.append({
                    "col": name,
                    "group": item["group"],
                    "node": item["node"],
                    "type": self.schema[name]
                })
            log.info(f"Loaded configuration with {len(self.tag_map)} tags.")
        except Exception as e:
            log.error(f"Failed to load machine config: {e}")
            raise

    def get_node(self, client, ns_idx, machine_name, group, tag):
        node_id_str = f"ns={ns_idx};s={machine_name}.{group}.{tag}"
        return client.get_node(node_id_str)

    def _run(self):
        """
        Main recording loop running in a separate thread.
        """
        log.info(f"Recorder started. Target: {OPC_URL}")

        while not self._stop_event.is_set():
            client = Client(OPC_URL)
            try:
                client.connect()
                ns_idx = client.get_namespace_index(NAMESPACE_URI)

                machine_nodes = {}
                for m in MACHINES:
                    nodes = []
                    for item in self.tag_map:
                        try:
                            node_obj = self.get_node(client, ns_idx, m, item["group"], item["node"])
                            nodes.append({**item, "obj": node_obj})
                        except Exception as e:
                            log.error(f"Failed to resolve {m}.{item['node']}: {e}")

                    machine_nodes[m] = nodes
                    add_machine_table(m, self.schema)

                log.info("Connected to OPC UA. Starting data collection...")

                while not self._stop_event.is_set():
                    start_time = time.time()

                    for m in MACHINES:
                        row = {"timestamp": datetime.now(timezone.utc)}

                        for item in machine_nodes[m]:
                            col = item["col"]
                            try:
                                val = item["obj"].get_value()
                                row[col] = item["type"](val)
                            except Exception:
                                row[col] = None

                        add_machine_table_row(m, self.schema, [row])

                    elapsed = time.time() - start_time
                    time.sleep(max(0.1, POLL_INTERVAL - elapsed))

            except Exception as e:
                log.error(f"Recorder connection error: {e}")
                if not self._stop_event.is_set():
                    time.sleep(5)
            finally:
                try:
                    client.disconnect()
                except:
                    pass
        log.info("Recorder thread stopped.")

    def start(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="RecorderThread")
            self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)


_recorder = MachineRecorder()


def start_background_recorder():
    _recorder.start()


def stop_background_recorder():
    _recorder.stop()