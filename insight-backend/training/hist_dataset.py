from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Dict

import numpy as np
import csv


@dataclass
class HistoricalDatasetConfig:
    """
    Configuration for building training and validation windows
    from simulator-generated historical CSVs.
    """
    paths: Sequence[Path]
    features: Sequence[str]
    seq_len: int
    machines: Optional[Sequence[int]] = None
    val_fraction: float = 0.1


def _ensure_paths(paths: Sequence[Path]) -> List[Path]:
    """
    Ensure all CSV paths exist and return them as a list.
    """
    resolved: List[Path] = []
    for p in paths:
        rp = Path(p).expanduser().resolve()
        if not rp.is_file():
            raise FileNotFoundError(f"CSV path does not exist: {rp}")
        resolved.append(rp)
    return resolved


def _parse_float(value: str) -> float:
    """
    Robust float parsing that handles boolean strings, similar to pandas.
    """
    s = value.strip()
    try:
        return float(s)
    except ValueError:
        lower = s.lower()
        if lower in ("true", "yes", "t", "on"):
            return 1.0
        if lower in ("false", "no", "f", "off"):
            return 0.0
        return 0.0


def _process_machine_data(
        rows: List[Dict[str, str]],
        features: Sequence[str],
        seq_len: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Convert a list of row dicts for a single machine into feature windows and labels.
    """
    rows.sort(key=lambda r: float(r.get("timestamp", 0)))

    n_samples = len(rows)
    n_features = len(features)

    X_full = np.zeros((n_samples, n_features), dtype=np.float32)
    y_full = np.zeros(n_samples, dtype=np.int8)

    feature_names = list(features)
    for i, row in enumerate(rows):
        for j, feat in enumerate(feature_names):
            val = row.get(feat, "0")
            X_full[i, j] = _parse_float(val)

        label = row.get("AnomalyLabel", "normal")
        y_full[i] = 0 if str(label) == "normal" else 1

    if n_samples < seq_len:
        return np.empty((0, seq_len, n_features), dtype=np.float32), np.empty((0,), dtype=np.int8)

    windows_X = np.lib.stride_tricks.sliding_window_view(X_full, (seq_len, n_features))[:, 0, :, :]

    windows_y_view = np.lib.stride_tricks.sliding_window_view(y_full, seq_len)
    windows_y = windows_y_view.max(axis=1)

    return windows_X, windows_y


def load_historical_windows(cfg: HistoricalDatasetConfig) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Load simulator CSVs and return training and validation windows.
    """
    data_by_machine: Dict[str, List[Dict[str, str]]] = {}

    allowed_machines = set(str(m) for m in cfg.machines) if cfg.machines else None

    for p in _ensure_paths(cfg.paths):
        with open(p, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                continue

            if "machine" not in reader.fieldnames:
                raise KeyError(f"Expected 'machine' column in {p.name}")
            if "AnomalyLabel" not in reader.fieldnames:
                raise KeyError(f"Expected 'AnomalyLabel' column in {p.name}")

            missing = [feat for feat in cfg.features if feat not in reader.fieldnames]
            if missing:
                raise KeyError(f"Missing expected feature columns in {p.name}: {missing}")

            for row in reader:
                m_id = row["machine"]
                if allowed_machines is not None and m_id not in allowed_machines:
                    continue

                if m_id not in data_by_machine:
                    data_by_machine[m_id] = []
                data_by_machine[m_id].append(row)

    if not data_by_machine:
        raise RuntimeError("No data loaded. Check CSV paths and machine IDs.")

    all_X: List[np.ndarray] = []
    all_y: List[np.ndarray] = []

    for m_id, rows in data_by_machine.items():
        X_m, y_m = _process_machine_data(rows, cfg.features, cfg.seq_len)
        if X_m.size > 0:
            all_X.append(X_m)
            all_y.append(y_m)

    if not all_X:
        raise RuntimeError("No windows constructed; check seq_len and dataset size.")

    X = np.concatenate(all_X, axis=0)
    y = np.concatenate(all_y, axis=0)

    normal_mask = (y == 0)
    X_normal = X[normal_mask]

    if X_normal.shape[0] < 2:
        raise RuntimeError("Not enough all-normal windows to form train/val split.")

    n_val = max(1, int(X_normal.shape[0] * cfg.val_fraction))
    X_train = X_normal[:-n_val]
    X_val = X_normal[-n_val:]

    return X_train, X_val, y