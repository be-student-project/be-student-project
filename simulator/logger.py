"""
CSV logging utilities for the production machine simulation.

This module defines DataLogger, which writes time-stamped state snapshots
from one or more MachineSimulator instances to disk in a columnar format
suitable for LSTM-based anomaly detection and LLM-based querying.
"""

import csv
import os
from typing import List

from simulation import MachineSimulator


class DataLogger:
    """
    Log state snapshots from simulated machines to a CSV file.

    Each row contains:
    - A simulation timestamp in seconds.
    - The machine name.
    - One column per OPC UA tag plus AnomalyLabel.

    The header is inferred from the first MachineSimulator snapshot.
    """

    def __init__(self, filepath: str, machines: List[MachineSimulator]):
        """
        Initialize a DataLogger and create the output CSV file.

        Parameters
        ----------
        filepath : str
            Path to the CSV file to create or overwrite.
        machines : list[MachineSimulator]
            Machines whose states will be logged at each time step.
        """
        self.filepath = filepath
        self.machines = machines
        self._file = None
        self._writer = None
        self._fieldnames = None

        directory = os.path.dirname(os.path.abspath(filepath))
        if directory and not os.path.exists(directory):
            os.makedirs(directory, exist_ok=True)

        self._open_file()

    def _open_file(self) -> None:
        """
        Open the CSV file and write the header row.
        """
        self._file = open(self.filepath, mode="w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)

        sample_state = self.machines[0].get_state_snapshot()
        self._fieldnames = list(sample_state.keys())

        header = ["Timestamp", "Machine"] + self._fieldnames
        self._writer.writerow(header)
        self._file.flush()

    def write_rows(self, sim_time_s: float, machines: List[MachineSimulator]) -> None:
        """
        Write one CSV row per machine for the given simulation time.

        Parameters
        ----------
        sim_time_s : float
            Simulation time in seconds since start.
        machines : list[MachineSimulator]
            Machines whose snapshots will be written.
        """
        for m in machines:
            state = m.get_state_snapshot()
            row = [sim_time_s, m.name] + [state[k] for k in self._fieldnames]
            self._writer.writerow(row)
        self._file.flush()

    def close(self) -> None:
        """
        Close the CSV file handle if it is open.
        """
        if self._file is not None:
            self._file.close()
            self._file = None
            self._writer = None
