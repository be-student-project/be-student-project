import argparse
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
import torch

from config import PATHS
from model.lstm_autoencoder import LSTMAutoencoder


def load_meta_and_scaler():
    """
    Load model metadata and scaler stats from artifacts.
    """
    import json

    meta_path = PATHS.artifacts / "meta.json"
    mean_path = PATHS.artifacts / "scaler_mean.npy"
    std_path = PATHS.artifacts / "scaler_std.npy"

    meta = json.loads(meta_path.read_text())
    mean = np.fromfile(mean_path, dtype=np.float32)
    std = np.fromfile(std_path, dtype=np.float32)
    std[std == 0] = 1.0

    return meta, mean, std


def load_hist_csvs_for_eval(
    paths: Sequence[Path],
    features: Sequence[str],
    machines: Sequence[int] | None,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Load historical CSVs and return stacked series and labels, ordered by time.
    """
    import csv

    per_machine: Dict[int, List[List[float]]] = {}
    per_machine_labels: Dict[int, List[str]] = {}

    wanted = list(features)
    for p in paths:
        with p.open("r", newline="") as f:
            reader = csv.reader(f)
            header = next(reader)
            idx = {name: i for i, name in enumerate(header)}

            m_idx = idx["machine"]
            lab_idx = idx["AnomalyLabel"]

            feat_idx = []
            for name in wanted:
                if name not in idx:
                    raise KeyError(f"Feature '{name}' not found in CSV {p}")
                feat_idx.append(idx[name])

            for row in reader:
                m_id = int(row[m_idx])
                if machines is not None and m_id not in machines:
                    continue
                vals = [float(row[i]) for i in feat_idx]
                lab = row[lab_idx]
                per_machine.setdefault(m_id, []).append(vals)
                per_machine_labels.setdefault(m_id, []).append(lab)

    if not per_machine:
        raise RuntimeError("No data found for the given CSVs/machines")

    X_list: List[np.ndarray] = []
    y_list: List[np.ndarray] = []
    for m_id, xs in per_machine.items():
        Xm = np.asarray(xs, dtype=np.float32)
        ym = np.asarray(per_machine_labels[m_id])
        X_list.append(Xm)
        y_list.append(ym)

    X_all = np.vstack(X_list)
    y_all = np.concatenate(y_list)
    return X_all, y_all


def make_windows_with_labels(
    X: np.ndarray,
    labels: np.ndarray,
    seq_len: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Build stride-1 windows and derive window-level labels.

    Returns:
      Xw: (N, seq_len, F)
      y_any_anom: (N,) bool
      y_scenario: (N,) str
    """
    T, F = X.shape
    if T < seq_len:
        return (
            np.empty((0, seq_len, F), dtype=X.dtype),
            np.empty((0,), dtype=bool),
            np.empty((0,), dtype=labels.dtype),
        )

    n_win = T - seq_len + 1
    Xw = np.lib.stride_tricks.sliding_window_view(X, (seq_len, F))[:, 0, :, :]
    yw_any = np.zeros((n_win,), dtype=bool)
    yw_scenario = np.empty((n_win,), dtype=labels.dtype)

    for i in range(n_win):
        seg = labels[i : i + seq_len]
        is_anom = seg != "normal"
        if not np.any(is_anom):
            yw_any[i] = False
            yw_scenario[i] = "normal"
        else:
            yw_any[i] = True
            anomalous = seg[is_anom]
            vals, counts = np.unique(anomalous, return_counts=True)
            yw_scenario[i] = vals[counts.argmax()]

    return Xw, yw_any, yw_scenario


def evaluate(
    Xw: np.ndarray,
    y_any_anom: np.ndarray,
    y_scenario: np.ndarray,
    meta: dict,
    mean: np.ndarray,
    std: np.ndarray,
) -> None:
    """
    Run the trained model on windows and compute metrics per scenario.
    """
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    F = len(meta["features"])
    T = int(meta["seq_len"])

    model = LSTMAutoencoder(
        n_features=F,
        hidden=int(meta["hidden"]),
        latent=int(meta["latent"]),
        layers=int(meta["layers"]),
        dropout=float(meta["dropout"]),
    ).to(device)
    model.load_state_dict(
        torch.load(PATHS.models / "lstm_ae.pt", map_location=device)
    )
    model.eval()

    X_scaled = ((Xw - mean) / std).astype(np.float32)

    with torch.no_grad():
        xb = torch.tensor(X_scaled).to(device)
        recon = model(xb).cpu().numpy()

    errs = ((recon - X_scaled) ** 2).mean(axis=(1, 2))
    threshold = float(meta["threshold_mse"])
    y_pred_anom = errs > threshold

    y_true_bin = y_any_anom
    scenarios = np.unique(y_scenario)

    def _prf(tp, fp, fn):
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        if prec + rec == 0:
            f1 = 0.0
        else:
            f1 = 2 * prec * rec / (prec + rec)
        return prec, rec, f1

    print("=== Binary normal vs anomaly ===")
    tp = np.sum((y_true_bin == True) & (y_pred_anom == True))
    fp = np.sum((y_true_bin == False) & (y_pred_anom == True))
    fn = np.sum((y_true_bin == True) & (y_pred_anom == False))
    tn = np.sum((y_true_bin == False) & (y_pred_anom == False))
    prec, rec, f1 = _prf(tp, fp, fn)
    print(f"TP={tp} FP={fp} FN={fn} TN={tn}")
    print(f"Precision={prec:.3f} Recall={rec:.3f} F1={f1:.3f}")
    print()

    print("=== Per anomaly scenario (one-vs-normal) ===")
    for scen in scenarios:
        if scen == "normal":
            continue
        mask = y_scenario == scen
        if not np.any(mask):
            continue
        y_true_s = y_true_bin[mask]
        y_pred_s = y_pred_anom[mask]
        tp = np.sum((y_true_s == True) & (y_pred_s == True))
        fp = np.sum((y_true_s == False) & (y_pred_s == True))
        fn = np.sum((y_true_s == True) & (y_pred_s == False))
        prec, rec, f1 = _prf(tp, fp, fn)
        print(f"[{scen}]")
        print(f"  windows={np.sum(mask)}")
        print(f"  TP={tp} FP={fp} FN={fn}")
        print(f"  Precision={prec:.3f} Recall={rec:.3f} F1={f1:.3f}")
    print()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--csv",
        nargs="+",
        required=True,
        help="One or more historical CSV files from the simulator",
    )
    parser.add_argument(
        "--machines",
        nargs="*",
        type=int,
        help="Optional list of machine IDs to include (e.g. 1 2 3)",
    )
    args = parser.parse_args()

    meta, mean, std = load_meta_and_scaler()
    feat_names = list(meta["features"])
    csv_paths = [Path(p) for p in args.csv]
    machines = args.machines if args.machines else None

    X_all, y_all = load_hist_csvs_for_eval(csv_paths, feat_names, machines)
    Xw, y_any_anom, y_scenario = make_windows_with_labels(
        X_all,
        y_all,
        int(meta["seq_len"]),
    )
    if Xw.shape[0] == 0:
        raise RuntimeError("No windows produced from historical data for evaluation")

    evaluate(Xw, y_any_anom, y_scenario, meta, mean, std)


if __name__ == "__main__":
    main()
