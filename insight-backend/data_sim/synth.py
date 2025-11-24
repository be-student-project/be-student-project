from __future__ import annotations

from typing import Tuple

import numpy as np

from config import FEATURES


def synth_normal_series(n_steps: int, seed: int | None = 42) -> np.ndarray:
    """
    Create a multivariate time series with simple baselines and noise.

    The synthetic series is only intended as a fallback for quick tests.
    It respects the current FEATURE dimensionality but does not attempt
    to emulate any particular physical process.
    """
    rng = np.random.default_rng(seed)
    f = len(FEATURES)
    X = np.zeros((n_steps, f), dtype=np.float32)

    base = np.linspace(0.0, 1.0, f, dtype=np.float32)
    X[0] = base

    t = np.arange(n_steps, dtype=np.float32)
    drift = 0.01 * np.sin(2.0 * np.pi * t / max(100, n_steps))

    noise_scale = 0.05
    for i in range(1, n_steps):
        step_noise = rng.normal(0.0, noise_scale, size=f).astype(np.float32)
        X[i] = X[i - 1] + step_noise
        X[i] += drift[i]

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
    return out


def synth_dataset(
    n_steps: int,
    seq_len: int,
    val_frac: float = 0.1,
    seed: int = 42,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Build train and validation windows from synthetic data.
    """
    X = synth_normal_series(n_steps=n_steps, seed=seed)
    windows = make_windows(X, seq_len=seq_len)
    n = len(windows)
    n_val = max(1, int(n * val_frac))
    return windows[:-n_val], windows[-n_val:]
