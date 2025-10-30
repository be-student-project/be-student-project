from __future__ import annotations
from typing import List, Dict, Any, Optional
import os, json
from datetime import datetime

DATE_FORMAT = "%Y-%m-%d %H:%M:%S%z"

class FileSource:
    def __init__(self, path: str):
        self.path = path
        with open(self.path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        self.sensors: List[Dict[str, Any]] = obj.get("sensors", [])
        self.readings: List[Dict[str, Any]] = obj.get("readings", [])
        # ISO datetimes to “YYYY-mm-dd HH:MM:SS+00:00” strings
        for r in self.readings:
            if "date" in r and isinstance(r["date"], str):
                continue

    def list_sensors(self) -> List[Dict[str, Any]]:
        return self.sensors

    def get_sensor(self, sensor_id: int) -> Optional[Dict[str, Any]]:
        for s in self.sensors:
            if int(s["id"]) == int(sensor_id):
                return s
        return None

    def get_sensor_readings(
        self, sensor_id: int, start: Optional[str], end: Optional[str]
    ) -> List[Dict[str, Any]]:
        rows = [r for r in self.readings if int(r["sensor_id"]) == int(sensor_id)]
        def _parse(s: Optional[str]) -> Optional[datetime]:
            if not s:
                return None
            try:
                if "T" in s and "+" not in s:
                    s = s.replace("T", " ") + "+00:00"
                return datetime.strptime(s, DATE_FORMAT)
            except Exception:
                return None

        start_dt = _parse(start)
        end_dt   = _parse(end)
        out: List[Dict[str, Any]] = []
        for r in rows:
            d = r["date"]
            if "T" in d and "+" not in d:
                d = d.replace("T", " ") + "+00:00"
            try:
                dt = datetime.strptime(d, DATE_FORMAT)
            except Exception:
                continue
            if start_dt and dt < start_dt:
                continue
            if end_dt and dt > end_dt:
                continue
            out.append(r)
        return out


def build_source():
    """
    Switchable data source:
    - DATA_SOURCE=file (default): use MOCK_FILE (JSON)
    - DATA_SOURCE=db: (future) import database_manager
    """
    mode = os.getenv("DATA_SOURCE", "file").lower()
    if mode == "db":
        from database.database_manager import get_all_sensors, get_sensor, get_sensor_readings  # noqa: F401
        return "db", None
    path = os.getenv("MOCK_FILE", "/app/mock/mock_data.json")
    return "file", FileSource(path)
