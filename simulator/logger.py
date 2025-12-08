import csv
import json
import os
import logging
from typing import Iterable

from simulation import MachineSimulator

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "machine_config.json")
logger = logging.getLogger("simulator.logger")

class DataLogger:
    """
    Simple CSV logger that records snapshots from one or more machine
    simulators at each simulation step.

    The schema is fixed so that it can be used directly for LSTM-E training
    and LLM-based querying.
    """

    def __init__(self, filepath: str, machines: Iterable[MachineSimulator]):
        self.filepath = filepath
        self.machines = list(machines)
        self._file = open(self.filepath, "w", newline="", encoding="utf-8")
        self._writer = None
        self._init_writer()

    def _init_writer(self) -> None:
        """
        Initialize the CSV writer and write the header row.
        """
        columns = ["timestamp", "machine"]

        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r") as f:
                    config = json.load(f)
                    # Extract the 'name' property from each config item
                    config_tags = [item["name"] for item in config]
                    columns.extend(config_tags)
            except Exception as e:
                logger.error(f"Failed to load machine_config.json for logger: {e}")
                # Fallback or exit? For now, we proceed, but the CSV might be incomplete
                # if get_state_snapshot returns keys we didn't define in header.
                # Ideally, this should match simulation.py's internal config.
        else:
            logger.warning(f"machine_config.json not found at {CONFIG_PATH}. CSV header may be incorrect.")

        # 3. Add internal simulation state fields that aren't OPC UA tags
        columns.append("AnomalyLabel")
        self._writer = csv.DictWriter(self._file, fieldnames=columns)
        self._writer.writeheader()

    def write_rows(self, sim_time_s: float, machines: Iterable[MachineSimulator]) -> None:
        """
        Write one row per machine to the CSV file for the given simulation time.
        """
        for idx, machine in enumerate(machines, start=1):
            snapshot = machine.get_state_snapshot()
            row = {"timestamp": sim_time_s, "machine": idx}
            row.update(snapshot)
            self._writer.writerow(row)
        self._file.flush()

    def close(self) -> None:
        """
        Close the underlying file handle, ignoring any errors.
        """
        try:
            self._file.close()
        except Exception:
            pass
