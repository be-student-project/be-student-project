from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Deque, Dict, List

import numpy as np
import torch

from config import PATHS, ModelConfig
from model.lstm_autoencoder import LSTMAutoencoder
import logging
from pathlib import Path

logger = logging.getLogger("insight.engine")

class AnomalyEngine:
    """
    Windowed anomaly scoring for multivariate time series using an LSTM autoencoder.

    Loads model artifacts from PATHS, keeps a per-equipment deque for streaming mode,
    and exposes batch and streaming scoring with per-feature MSE breakdown.
    """

    def __init__(self, device: str | None = None):
        """
        Initialize model, normalization statistics, and runtime buffers.
        """
        artifacts_root = PATHS.artifacts
        models_root = PATHS.models
        required = [
            models_root / "lstm_ae.pt",
            artifacts_root / "meta.json",
            artifacts_root / "scaler_mean.npy",
            artifacts_root / "scaler_std.npy",
        ]
        missing = [str(p) for p in required if not p.exists()]
        if missing:
            logger.error("Model artifacts missing. The anomaly engine cannot start.")
            for p in missing:
                logger.error("Missing artifact: %s", p)
            raise FileNotFoundError(
                "One or more model artifacts are missing. "
                "Run `python -m training.train` inside the insight image to train "
                "on simulator data before starting the API container."
            )
        meta = json.loads((PATHS.artifacts / "meta.json").read_text())
        self.features: List[str] = list(meta["features"])
        self.seq_len: int = int(meta["seq_len"])
        self.threshold: float = float(meta["threshold_mse"])

        self.mean = np.fromfile(PATHS.artifacts / "scaler_mean.npy", dtype=np.float32)
        self.std = np.fromfile(PATHS.artifacts / "scaler_std.npy", dtype=np.float32)
        self.std[self.std == 0] = 1.0

        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.model = LSTMAutoencoder(
            n_features=len(self.features),
            hidden=int(meta["hidden"]),
            latent=int(meta["latent"]),
            layers=int(meta["layers"]),
            dropout=float(meta["dropout"]),
        ).to(self.device)
        self.model.load_state_dict(torch.load(PATHS.models / "lstm_ae.pt", map_location=self.device))
        self.model.eval()

        self._buffers: Dict[str, Deque[List[float]]] = {}

    def _scale(self, x: np.ndarray) -> np.ndarray:
        """
        Apply per-feature standardization using loaded mean/std.
        """
        return ((x - self.mean) / self.std).astype(np.float32)

    def score_batch(self, samples: List[Dict[str, float]]) -> Dict:
        """
        Score a batch of samples. Pads or trims to seq_len as needed.
        Returns a dict with anomaly flag, score, threshold, per_feature MSE, and seq_len.
        """
        f_order = self.features
        arr = np.array([[s[f] for f in f_order] for s in samples], dtype=np.float32)
        if arr.shape[0] < self.seq_len:
            pad = np.repeat(arr[-1:], self.seq_len - arr.shape[0], axis=0)
            arr = np.vstack([arr, pad])
        elif arr.shape[0] > self.seq_len:
            arr = arr[-self.seq_len:]

        x = self._scale(arr)[None, ...]
        with torch.no_grad():
            xb = torch.tensor(x).to(self.device)
            recon = self.model(xb).cpu().numpy()[0]
        err = (recon - x[0]) ** 2
        score = float(err.mean())
        per_feature = {f: float(err[:, i].mean()) for i, f in enumerate(f_order)}
        return {
            "anomaly": bool(score > self.threshold),
            "score": score,
            "threshold": float(self.threshold),
            "per_feature": per_feature,
            "seq_len": int(self.seq_len),
        }

    def score_stream_sample(self, equipment_id: str, sample: Dict[str, float]) -> Dict:
        """
        Push a single sample for an equipment id; once the window is full, return a scoring result.
        Otherwise return {"ready": False, "missing": remaining}.
        """
        buf = self._buffers.setdefault(equipment_id, deque(maxlen=self.seq_len))
        buf.append([sample[f] for f in self.features])
        if len(buf) < self.seq_len:
            return {"ready": False, "missing": self.seq_len - len(buf)}

        arr = np.array(buf, dtype=np.float32)
        x = self._scale(arr)[None, ...]
        with torch.no_grad():
            recon = self.model(torch.tensor(x).to(self.device)).cpu().numpy()[0]
        err = (recon - x[0]) ** 2
        score = float(err.mean())
        per_feature = {f: float(err[:, i].mean()) for i, f in enumerate(self.features)}
        return {
            "ready": True,
            "anomaly": bool(score > self.threshold),
            "score": score,
            "threshold": float(self.threshold),
            "per_feature": per_feature,
        }
