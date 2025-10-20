import numpy as np
from typing import Tuple
from config import FEATURES

def synth_normal_series(n_steps: int, seed: int | None = 42) -> np.ndarray:
    """
    Create a multivariate time series with realistic baselines, noise and weak correlations.
    Returns array shape (n_steps, n_features) in FEATURE order.
    """
    rng = np.random.default_rng(seed)
    f = len(FEATURES)
    X = np.zeros((n_steps, f), dtype=np.float32)

    # Baselines (per feature)
    base = np.array([20.0, 1.0, 50.0, 30.0, 220.0, 1000.0], dtype=np.float32)

    # Simple seasonalities (sine waves) and random walk noise
    t = np.arange(n_steps, dtype=np.float32)
    season_T = 0.6 * np.sin(2*np.pi*t/600)   # slow drift for Temperature
    season_H = 1.0 * np.sin(2*np.pi*t/900)   # slower for Humidity

    # Random walk incremental noise (small)
    rw = rng.normal(0, [0.05,0.01,0.5,0.2,0.5,4.0], size=(n_steps, f)).astype(np.float32)
    X[0] = base
    for i in range(1, n_steps):
        X[i] = X[i-1] + rw[i]
    # Inject seasonality on some channels
    X[:,0] += season_T
    X[:,3] += season_H

    # Lightly correlate Watts with Torque and Voltage
    watts_idx = FEATURES.index("Watts")
    torque_idx = FEATURES.index("Torque")
    volt_idx = FEATURES.index("Voltage")
    X[:, watts_idx] = 0.6*X[:, watts_idx] + 0.3*(8.0*X[:, torque_idx]) + 0.1*(3.0*X[:, volt_idx]) + rng.normal(0, 5.0, n_steps)

    # Clamp to reasonable ranges
    mins = np.array([0,0,0,0,180,0], dtype=np.float32)
    maxs = np.array([120,10,500,100,260,100000], dtype=np.float32)
    X = np.clip(X, mins, maxs)
    return X

def make_windows(X: np.ndarray, seq_len: int) -> np.ndarray:
    """
    Turn (T, F) into windows (N, seq_len, F) using stride-1 sliding window.
    """
    T, F = X.shape
    N = max(0, T - seq_len + 1)
    if N == 0:
        return np.empty((0, seq_len, F), dtype=X.dtype)

    out = np.lib.stride_tricks.sliding_window_view(X, (seq_len, F))[:, 0, :, :]
    assert out.shape == (N, seq_len, F), f"Unexpected window shape {out.shape}, expected {(N, seq_len, F)}"
    return out

def synth_dataset(n_steps: int, seq_len: int, val_frac: float = 0.1, seed: int = 42) -> Tuple[np.ndarray, np.ndarray]:
    X = synth_normal_series(n_steps=n_steps, seed=seed)
    windows = make_windows(X, seq_len=seq_len)
    n = len(windows)
    n_val = max(1, int(n*val_frac))
    return windows[:-n_val], windows[-n_val:]
