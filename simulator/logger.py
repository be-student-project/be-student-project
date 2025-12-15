import csv
from typing import Iterable

from simulation import MachineSimulator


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
        columns = [
            "timestamp",
            "machine",
            "MachineRunning",
            "MasterProdPhaseError",
            "BagsPerRoll",
            "BagCount",
            "AxisMaster",
            "ProductRegMode",
            "DualMode",
            "LayOn",
            "SpeedOffset",
            "Web1",
            "Web2",
            "DiffBetwLanes",
            "AxisInfeedNipLeft",
            "AxisInfeedNipRight",
            "AxisInfeedNip",
            "AxisSeparationNip",
            "AxisWindingBeltLeft",
            "AxisWindingBeltRight",
            "AxisWindingBelt",
            "OnRollPosMM",
            "OnRollPosMMs",
            "ChuckSpeedRPM",
            "ChuckSpeedMMs",
            "MissingRegMarks",
            "IonizationStatus",
            "SparkSensitivity",
            "GuideBelts",
            "TapeLength",
            "WaitOffset",
            "PrepareTapeMs",
            "AlarmsActive",
            "AlarmsUnacknowledged",
            "SystemTagCurrentScreenId",
            "Notification",
            "QrCodeTag",
            "AnomalyLabel",
        ]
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
