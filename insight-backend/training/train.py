from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, TensorDataset

from config import FEATURES, PATHS, ModelConfig
from data_sim.synth import synth_dataset
from model.lstm_autoencoder import LSTMAutoencoder
from training.hist_dataset import HistoricalDatasetConfig, load_historical_windows


def compute_threshold(recon_errs: np.ndarray, quantile: float = 0.995) -> float:
    """
    Compute an MSE threshold as the given quantile of validation errors.
    """
    return float(np.quantile(recon_errs, quantile))


def _fit_scaler(train_win: np.ndarray) -> StandardScaler:
    """
    Fit a StandardScaler on training windows.
    """
    _, T, F = train_win.shape
    flat = train_win.reshape(-1, F)
    scaler = StandardScaler().fit(flat)
    return scaler


def _scale_windows(windows: np.ndarray, scaler: StandardScaler) -> np.ndarray:
    """
    Apply a fitted StandardScaler to a window tensor.
    """
    N, T, F = windows.shape
    flat = windows.reshape(-1, F)
    scaled = scaler.transform(flat).reshape(N, T, F)
    return scaled.astype(np.float32)


def _build_model(cfg: ModelConfig, n_features: int) -> LSTMAutoencoder:
    """
    Construct an LSTM autoencoder for the given feature count and config.
    """
    model = LSTMAutoencoder(
        n_features=n_features,
        hidden=cfg.hidden,
        latent=cfg.latent,
        layers=cfg.layers,
        dropout=cfg.dropout,
    )
    return model


def main(args: argparse.Namespace):
    """
    Train an LSTM autoencoder on either synthetic or historical simulator data.

    When --csv is provided, CSV-based historical data from the simulator is used.
    Otherwise, a synthetic series is generated for quick testing.
    """
    cfg = ModelConfig(
        seq_len=args.seq_len,
        hidden=args.hidden,
        latent=args.latent,
        layers=args.layers,
        dropout=args.dropout,
    )

    feature_names = list(FEATURES)
    F = len(feature_names)
    print(f"Using {F} features: {feature_names}")

    if args.csv:
        csv_paths = [Path(p) for p in args.csv]
        machines = [int(m) for m in args.machines] if args.machines else None
        hist_cfg = HistoricalDatasetConfig(
            paths=csv_paths,
            features=feature_names,
            seq_len=cfg.seq_len,
            machines=machines,
            val_fraction=args.val_frac,
        )
        train_win, val_win, y_all = load_historical_windows(hist_cfg)
        print(
            f"Historical dataset: train_windows={train_win.shape[0]} "
            f"val_windows={val_win.shape[0]} total_windows={y_all.shape[0]}"
        )
    else:
        train_win, val_win = synth_dataset(
            n_steps=args.samples,
            seq_len=cfg.seq_len,
            val_frac=args.val_frac,
            seed=args.seed,
        )
        print(
            f"Synthetic dataset: train_windows={train_win.shape[0]} "
            f"val_windows={val_win.shape[0]}"
        )

    scaler = _fit_scaler(train_win)
    Xtr = _scale_windows(train_win, scaler)
    Xval = _scale_windows(val_win, scaler)

    tr = torch.tensor(Xtr)
    va = torch.tensor(Xval)
    tr_ds = TensorDataset(tr, tr)
    va_ds = TensorDataset(va, va)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = _build_model(cfg, n_features=F).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    crit = nn.MSELoss()

    tr_loader = DataLoader(tr_ds, batch_size=args.batch, shuffle=True, drop_last=True)
    va_loader = DataLoader(va_ds, batch_size=args.batch, shuffle=False, drop_last=False)

    best_val = float("inf")
    for epoch in range(1, args.epochs + 1):
        model.train()
        loss_sum = 0.0
        for xb, yb in tr_loader:
            xb = xb.to(device)
            yb = yb.to(device)
            opt.zero_grad()
            recon = model(xb)
            loss = crit(recon, yb)
            loss.backward()
            opt.step()
            loss_sum += loss.item() * xb.size(0)

        model.eval()
        val_sum = 0.0
        with torch.no_grad():
            for xb, yb in va_loader:
                xb = xb.to(device)
                yb = yb.to(device)
                recon = model(xb)
                val_sum += crit(recon, yb).item() * xb.size(0)

        avg_tr = loss_sum / len(tr_ds)
        avg_va = val_sum / len(va_ds)
        print(f"[{epoch}/{args.epochs}] train={avg_tr:.6f} val={avg_va:.6f}")

        if avg_va < best_val:
            best_val = avg_va
            torch.save(model.state_dict(), PATHS.models / "lstm_ae.pt")

    model.load_state_dict(torch.load(PATHS.models / "lstm_ae.pt", map_location=device))
    model.eval()
    with torch.no_grad():
        xb = torch.tensor(Xval).to(device)
        recon = model(xb).cpu().numpy()
    errs = ((recon - Xval) ** 2).mean(axis=(1, 2))
    thr = compute_threshold(errs, quantile=args.quantile)
    print(f"Calibrated threshold (q={args.quantile}): {thr:.6f}")

    (PATHS.artifacts / "scaler_mean.npy").write_bytes(
        scaler.mean_.astype(np.float32).tobytes()
    )
    (PATHS.artifacts / "scaler_std.npy").write_bytes(
        scaler.scale_.astype(np.float32).tobytes()
    )
    meta = {
        "features": feature_names,
        "seq_len": cfg.seq_len,
        "hidden": cfg.hidden,
        "latent": cfg.latent,
        "layers": cfg.layers,
        "dropout": cfg.dropout,
        "threshold_mse": thr,
        "val_mse_mean": float(errs.mean()),
        "val_mse_std": float(errs.std()),
    }
    (PATHS.artifacts / "meta.json").write_text(json.dumps(meta, indent=2))
    print("Saved model and artifacts.")

    if args.export_onnx:
        model_cpu = _build_model(cfg, n_features=F)
        model_cpu.load_state_dict(
            torch.load(PATHS.models / "lstm_ae.pt", map_location="cpu")
        )
        model_cpu.eval()
        dummy = torch.zeros(1, cfg.seq_len, F, dtype=torch.float32)
        torch.onnx.export(
            model_cpu,
            dummy,
            PATHS.models / "lstm_ae.onnx",
            input_names=["x"],
            output_names=["recon"],
            dynamic_axes={"x": {0: "batch"}, "recon": {0: "batch"}},
            opset_version=17,
        )
        print("Exported ONNX to models/lstm_ae.onnx")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--epochs", type=int, default=8)
    p.add_argument("--samples", type=int, default=20000, help="timesteps for synthetic mode")
    p.add_argument("--seq-len", type=int, default=60)
    p.add_argument("--hidden", type=int, default=64)
    p.add_argument("--latent", type=int, default=32)
    p.add_argument("--layers", type=int, default=1)
    p.add_argument("--dropout", type=float, default=0.0)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--quantile", type=float, default=0.995)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument(
        "--csv",
        nargs="+",
        help="One or more simulator CSV files (historical_generator output).",
    )
    p.add_argument(
        "--machines",
        nargs="*",
        help="Optional list of machine ids (e.g. 1 2 3) to include.",
    )
    p.add_argument(
        "--val-frac",
        type=float,
        default=0.1,
        help="Fraction of normal windows to use for validation.",
    )
    p.add_argument("--export-onnx", action="store_true")
    main(p.parse_args())
