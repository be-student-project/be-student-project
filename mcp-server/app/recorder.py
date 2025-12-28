import time
import os
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Dict, Any, List
from opcua import Client

from database.database_manager import add_machine_table, add_machine_table_row

# Import optimization schema creation to ensure tables exist
try:
    from optimization.database_schema import create_schema
    OPTIMIZATION_SCHEMA_AVAILABLE = True
except ImportError:
    OPTIMIZATION_SCHEMA_AVAILABLE = False
    logging.warning("Optimization schema module not available - optimization tables will not be auto-created")

OPC_URL = os.getenv("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840")
POLL_INTERVAL = float(os.getenv("OPCUA_POLL_INTERVAL", "1.0"))
BASE_NAME = os.getenv("OPCUA_EQUIPMENT_NAME", "Machine")
TRY_COUNT = int(os.getenv("OPCUA_EQUIPMENT_COUNT", "3"))
MACHINES = [f"{BASE_NAME}{i}" for i in range(1, TRY_COUNT + 1)]
NAMESPACE_URI = "http://beijer/sim"
CONFIG_FILE = os.path.join(os.path.dirname(__file__), "machine_config.json")

BATCH_SIZE = int(os.getenv("DB_BATCH_SIZE", "10"))
FLUSH_INTERVAL = float(os.getenv("DB_FLUSH_INTERVAL", "10.0"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
log = logging.getLogger("recorder")


class MachineRecorder:
    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread = None
        self.schema: Dict[str, Any] = {"created_at": datetime}
        self.tag_map: List[Dict[str, Any]] = []
        self._load_config()

        self.buffers: Dict[str, List[Dict[str, Any]]] = {m: [] for m in MACHINES}
        self.last_flush: Dict[str, float] = {m: time.time() for m in MACHINES}
        self._optimization_schema_initialized = False

    def _load_config(self) -> None:
        """
        Load schema and tag mapping from shared JSON.
        """
        if not os.path.exists(CONFIG_FILE):
            log.error(f"Config file not found at {CONFIG_FILE}")
            return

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

    def get_node(self, client, ns_idx, machine_name, group, tag) -> Dict[str, Any]:
        node_id_str = f"ns={ns_idx};s={machine_name}.{group}.{tag}"
        return client.get_node(node_id_str)

    def _flush_buffer(self, machine: str) -> None:
        """
        Write accumulated rows for a specific machine to the database.
        """
        rows = self.buffers[machine]
        if not rows:
            return

        ok, msg = add_machine_table_row(machine, self.schema, rows)
        if ok:
            #log.info(f"Flushed {len(rows)} rows for {machine}")
            pass
        else:
            log.error(f"Failed to flush {machine}: {msg}")

        self.buffers[machine].clear()
        self.last_flush[machine] = time.time()

    def _run(self) -> None:
        """
        Main recording loop running in a separate thread.
        """
        log.info(f"Recorder started. Target: {OPC_URL} | Batch Size: {BATCH_SIZE} | Flush Interval: {FLUSH_INTERVAL}s")

        while not self._stop_event.is_set():
            client = Client(OPC_URL)
            try:
                client.connect()
                ns_idx = client.get_namespace_index(NAMESPACE_URI)

                # Ensure optimization database schema exists (only once per session)
                if OPTIMIZATION_SCHEMA_AVAILABLE and not self._optimization_schema_initialized:
                    try:
                        from database.connection import get_db_connection
                        conn = get_db_connection()
                        cursor = conn.cursor()

                        # Check if optimization tables already exist
                        cursor.execute("SHOW TABLES LIKE 'optimizer_states'")
                        table_exists = cursor.fetchone() is not None

                        if not table_exists:
                            create_schema(conn)
                            log.info("✅ Optimization database schema created")
                        else:
                            log.debug("Optimization database schema already exists")

                        cursor.close()
                        conn.close()
                        self._optimization_schema_initialized = True
                    except Exception as e:
                        log.error(f"Failed to verify/create optimization schema: {e}")
                        # Continue anyway - sensor data collection can still work

                machine_nodes = {}
                for m in MACHINES:
                    # Ensure table exists for this machine
                    success, message = add_machine_table(m, self.schema)
                    if success:
                        log.info(f"Database table ready for {m}: {message}")
                    elif "already exists" in message:
                        log.debug(f"Database table already exists for {m}")
                    else:
                        log.error(f"Failed to create/verify table for {m}: {message}")
                        # Continue anyway - table might still work if it exists

                    nodes = []
                    for item in self.tag_map:
                        try:
                            node_obj = self.get_node(client, ns_idx, m, item["group"], item["node"])
                            nodes.append({**item, "obj": node_obj})
                        except Exception as e:
                            log.warning(f"Failed to resolve {m}.{item['node']}: {e}")
                    machine_nodes[m] = nodes

                log.info("Connected to OPC UA. Starting data collection...")

                while not self._stop_event.is_set():
                    loop_start = time.time()

                    for m in MACHINES:
                        row = {"created_at": datetime.now(timezone.utc)}
                        for item in machine_nodes[m]:
                            col = item["col"]
                            try:
                                val = item["obj"].get_value()
                                row[col] = item["type"](val)
                            except Exception:
                                row[col] = None

                        self.buffers[m].append(row)

                        time_since_flush = time.time() - self.last_flush[m]
                        if len(self.buffers[m]) >= BATCH_SIZE or time_since_flush >= FLUSH_INTERVAL:
                            self._flush_buffer(m)

                    elapsed = time.time() - loop_start
                    time.sleep(max(0.1, POLL_INTERVAL - elapsed))

            except Exception as e:
                log.error(f"Recorder connection error: {e}. Retrying in 5s...")

                for m in MACHINES:
                    if self.buffers[m]:
                        self._flush_buffer(m)

                if not self._stop_event.is_set():
                    time.sleep(5)
            finally:
                try:
                    client.disconnect()
                except:
                    pass
        log.info("Recorder thread stopped.")

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="RecorderThread")
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)


_recorder = MachineRecorder()


def start_background_recorder() -> None:
    _recorder.start()


def stop_background_recorder() -> None:
    _recorder.stop()