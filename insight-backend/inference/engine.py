import json
from pathlib import Path
from collections import deque
import numpy as np
import torch

from config import PATHS, ModelConfig, FEATURES
from model.lstm_autoencoder import LSTMAutoencoder

class AnomalyEngine:
    def __init__(self, device: str | None = None):
        self.meta = json.loads((PATHS.artifacts / "meta.json").read_text())
        self.features = self.meta["features"]
        self.seq_len = self.meta["seq_len"]
        self.threshold = self.meta["threshold_mse"]

        self.mean = np.fromfile(PATHS.artifacts / "scaler_mean.npy", dtype=np.float32)
        self.std  = np.fromfile(PATHS.artifacts / "scaler_std.npy", dtype=np.float32)
        self.std[self.std == 0] = 1.0

        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.model = LSTMAutoencoder(
            n_features=len(self.features),
            hidden=self.meta["hidden"],
            latent=self.meta["latent"],
            layers=self.meta["layers"],
            dropout=self.meta["dropout"],
        ).to(self.device)
        self.model.load_state_dict(torch.load(PATHS.models / "lstm_ae.pt", map_location=self.device))
        self.model.eval()

        # streaming buffer per equipment
        self.buffers: dict[str, deque] = {}

    def _scale(self, x: np.ndarray) -> np.ndarray:
        return ((x - self.mean) / self.std).astype(np.float32)

    def score_batch(self, samples: list[dict]) -> dict:
        """
        samples: list of {feature: value}
        Returns { "anomaly": bool, "score": float, "per_feature": {f: float}, "seq_len": int }
        """
        F = len(self.features)
        arr = np.array([[s[f] for f in self.features] for s in samples], dtype=np.float32)  # (T, F)
        if arr.shape[0] < self.seq_len:
            # pad (repeat last) to reach seq_len
            pad = np.repeat(arr[-1:], self.seq_len - arr.shape[0], axis=0)
            arr = np.vstack([arr, pad])
        elif arr.shape[0] > self.seq_len:
            arr = arr[-self.seq_len:]

        x = self._scale(arr)[None, ...]  # (1, seq, F)
        with torch.no_grad():
            xb = torch.tensor(x).to(self.device)
            recon = self.model(xb).cpu().numpy()[0]
        err_mat = (recon - x[0])**2  # (seq, F)
        score = float(err_mat.mean())
        per_feat = {f: float(err_mat[:,i].mean()) for i,f in enumerate(self.features)}
        return {
            "anomaly": bool(score > self.threshold),
            "score": score,
            "threshold": float(self.threshold),
            "per_feature": per_feat,
            "seq_len": int(self.seq_len),
        }

    def score_stream_sample(self, equipment_id: str, sample: dict) -> dict:
        """
        Streaming mode: push one sample, evaluate when window is full.
        """
        buf = self.buffers.setdefault(equipment_id, deque(maxlen=self.seq_len))
        buf.append([sample[f] for f in self.features])
        if len(buf) < self.seq_len:
            return {"ready": False, "missing": self.seq_len - len(buf)}
        arr = np.array(buf, dtype=np.float32)
        x = self._scale(arr)[None, ...]
        with torch.no_grad():
            recon = self.model(torch.tensor(x).to(self.device)).cpu().numpy()[0]
        err_mat = (recon - x[0])**2
        score = float(err_mat.mean())
        per_feat = {f: float(err_mat[:,i].mean()) for i,f in enumerate(self.features)}
        return {"ready": True, "anomaly": bool(score > self.threshold), "score": score, "threshold": float(self.threshold), "per_feature": per_feat}
