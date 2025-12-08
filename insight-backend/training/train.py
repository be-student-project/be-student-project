import argparse
import json
from pathlib import Path
from typing import Dict, List, Sequence

import numpy as np
import torch
from torch.utils.data import DataLoader, TensorDataset
import torch.nn as nn
from sklearn.preprocessing import StandardScaler

from config import PATHS, ModelConfig, FEATURES
from model.lstm_autoencoder import LSTMAutoencoder


def compute_threshold(recon_errs: np.ndarray, quantile: float = 0.995) -> float:
    """
    Compute a percentile-based threshold over reconstruction errors.
    """
    return float(np.quantile(recon_errs, quantile))


def _parse_numeric(feature_name: str, raw: str) -> float:
    """
    Parse a CSV field into a float.

    Supports numeric strings and boolean-like strings:
      - "True"/"False", "yes"/"no", "on"/"off" (case-insensitive)
        mapped to 1.0 / 0.0.
    """
    s = raw.strip()
    try:
        return float(s)
    except ValueError:
        sl = s.lower()
        if sl in ("true", "t", "yes", "y", "on"):
            return 1.0
        if sl in ("false", "f", "no", "n", "off"):
            return 0.0
        raise ValueError(f"Cannot parse value '{raw}' for feature '{feature_name}'")


def _build_normal_windows(
    X: np.ndarray,
    labels: np.ndarray,
    seq_len: int,
    normal_label: str,
) -> np.ndarray:
    """
    Build stride-1 windows from a single time series and keep only fully normal windows.
    """
    T, F = X.shape
    if T < seq_len:
        return np.empty((0, seq_len, F), dtype=X.dtype)

    win_X = np.lib.stride_tricks.sliding_window_view(X, (seq_len, F))[:, 0, :, :]
    win_labels = np.lib.stride_tricks.sliding_window_view(labels, seq_len)
    mask = np.all(win_labels == normal_label, axis=1)
    return win_X[mask]


def load_hist_csvs(
    paths: Sequence[str],
    features: Sequence[str],
    machines: Sequence[int] | None,
    seq_len: int,
    normal_label: str,
) -> np.ndarray:
    """
    Load simulator CSVs and return stacked normal windows across all machines.
    """
    import csv

    per_machine: Dict[int, List[List[float]]] = {}
    per_machine_labels: Dict[int, List[str]] = {}

    wanted = list(features)
    for p in paths:
        path_obj = Path(p)
        with path_obj.open("r", newline="") as f:
            reader = csv.reader(f)
            header = next(reader)
            idx = {name: i for i, name in enumerate(header)}

            try:
                machine_idx = idx["machine"]
                label_idx = idx["AnomalyLabel"]
            except KeyError as e:
                raise KeyError(f"Required column missing in {p}: {e}") from e

            feat_idx = []
            for name in wanted:
                if name not in idx:
                    raise KeyError(f"Feature '{name}' not found in CSV {p}")
                feat_idx.append(idx[name])

            for row in reader:
                if not row or len(row) <= machine_idx:
                    continue
                m_id = int(row[machine_idx])
                if machines is not None and m_id not in machines:
                    continue
                vals = [
                    _parse_numeric(name, row[i])
                    for name, i in zip(wanted, feat_idx)
                ]
                lab = row[label_idx]
                per_machine.setdefault(m_id, []).append(vals)
                per_machine_labels.setdefault(m_id, []).append(lab)

    if not per_machine:
        raise RuntimeError("No matching data found for the given CSVs/machines")

    all_windows: List[np.ndarray] = []
    for m_id, xs in per_machine.items():
        Xm = np.asarray(xs, dtype=np.float32)
        ym = np.asarray(per_machine_labels[m_id])
        w = _build_normal_windows(Xm, ym, seq_len=seq_len, normal_label=normal_label)
        if w.shape[0] > 0:
            all_windows.append(w)

    if not all_windows:
        raise RuntimeError("No fully normal windows found in the historical data")

    Xw = np.vstack(all_windows)
    return Xw


def train_from_csv(args):
    """
    Train an LSTM autoencoder on simulator historical CSVs only.
    """
    feat_names = list(FEATURES)
    cfg = ModelConfig(
        features=tuple(feat_names),
        seq_len=args.seq_len,
        hidden=args.hidden,
        latent=args.latent,
        layers=args.layers,
        dropout=args.dropout,
    )

    csv_paths = list(args.csv)
    machines = args.machines if args.machines else None
    Xw_normal = load_hist_csvs(
        csv_paths,
        feat_names,
        machines,
        seq_len=cfg.seq_len,
        normal_label=args.normal_label,
    )

    F = len(feat_names)
    T = cfg.seq_len
    train_flat = Xw_normal.reshape(-1, F)
    scaler = StandardScaler().fit(train_flat)

    def scale(w: np.ndarray) -> np.ndarray:
        s = scaler.transform(w.reshape(-1, F)).reshape(-1, T, F)
        return s.astype(np.float32)

    X_scaled = scale(Xw_normal)

    val_frac = args.val_frac
    n_total = X_scaled.shape[0]
    n_val = max(1, int(n_total * val_frac))
    Xtr = X_scaled[:-n_val]
    Xval = X_scaled[-n_val:]

    _train_core(args, cfg, scaler, Xtr, Xval)


def _train_core(
    args,
    cfg: ModelConfig,
    scaler: StandardScaler,
    Xtr: np.ndarray,
    Xval: np.ndarray,
) -> None:
    """
    Core training loop for the LSTM autoencoder.
    """
    F = len(cfg.features)
    T = cfg.seq_len

    tr = torch.tensor(Xtr)
    va = torch.tensor(Xval)
    tr_ds = TensorDataset(tr, tr)
    va_ds = TensorDataset(va, va)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = LSTMAutoencoder(
        n_features=F,
        hidden=cfg.hidden,
        latent=cfg.latent,
        layers=cfg.layers,
        dropout=cfg.dropout,
    ).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    crit = nn.MSELoss()

    tr_loader = DataLoader(tr_ds, batch_size=args.batch, shuffle=True, drop_last=True)
    va_loader = DataLoader(va_ds, batch_size=args.batch, shuffle=False, drop_last=False)

    best = float("inf")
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

        if avg_va < best:
            best = avg_va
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
        "features": list(cfg.features),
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
        model_cpu = LSTMAutoencoder(
            n_features=F,
            hidden=cfg.hidden,
            latent=cfg.latent,
            layers=cfg.layers,
            dropout=cfg.dropout,
        )
        model_cpu.load_state_dict(
            torch.load(PATHS.models / "lstm_ae.pt", map_location="cpu")
        )
        model_cpu.eval()
        dummy = torch.zeros(1, T, F, dtype=torch.float32)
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


def main(args):
    """
    Entry point for CSV-based training.
    """
    if not args.csv:
        raise SystemExit("At least one --csv file is required for training")
    train_from_csv(args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--seq-len", type=int, default=60)
    parser.add_argument("--hidden", type=int, default=64)
    parser.add_argument("--latent", type=int, default=32)
    parser.add_argument("--layers", type=int, default=1)
    parser.add_argument("--dropout", type=float, default=0.0)
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--quantile", type=float, default=0.995)
    parser.add_argument(
        "--csv",
        nargs="+",
        help="One or more historical CSV files generated by the simulator",
    )
    parser.add_argument(
        "--machines",
        nargs="*",
        type=int,
        help="Optional list of machine IDs to include (e.g. 1 2 3)",
    )
    parser.add_argument(
        "--val-frac",
        type=float,
        default=0.1,
        help="Fraction of normal windows used for validation",
    )
    parser.add_argument(
        "--normal-label",
        type=str,
        default="normal",
        help="Label value that denotes normal operation in AnomalyLabel",
    )
    parser.add_argument("--export-onnx", action="store_true")
    main(parser.parse_args())
