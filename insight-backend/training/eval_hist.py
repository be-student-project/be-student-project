from __future__ import annotations

"""
Offline evaluation of a trained LSTM autoencoder on historical CSV data.

This script reads one or more history CSV files with a structure similar to
the simulator export (including an AnomalyLabel column), builds sliding
windows per machine, runs the AnomalyEngine on each window, and compares the
binary anomaly decisions against the scripted ground truth labels.

The evaluation answers two questions.

1. Overall: How well does the model separate normal windows from any
   anomalous window aggregated over all scenarios.
2. Per scenario: For each specific non-normal AnomalyLabel, how well does
   the model distinguish that scenario from normal operation when we look
   only at windows whose label is either that scenario or normal.

The model never sees the labels when scoring. It only uses the feature set
defined in meta.json and the saved scaler statistics from training. The
AnomalyLabel is used exclusively for ground truth evaluation.
"""

import argparse
import csv
from collections import Counter, defaultdict
from typing import DefaultDict, Dict, Iterable, List, Sequence, Tuple

import numpy as np

from inference.engine import AnomalyEngine


def _parse_float(value: str) -> float:
    """
    Convert a CSV cell to a float value suitable for model input.

    Recognises common boolean encodings such as "True" and "False" and
    returns 1.0 and 0.0 respectively. Any unparsable value is mapped to 0.0
    to keep the evaluation robust against unexpected tokens.
    """
    s = value.strip()
    lower = s.lower()
    if lower in ("true", "t", "yes", "y"):
        return 1.0
    if lower in ("false", "f", "no", "n"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _safe_div(num: float, den: float) -> float:
    """
    Compute a safe division that returns 0.0 if the denominator is zero.
    """
    if den == 0.0:
        return 0.0
    return num / den


def _load_per_machine_sequences(
    csv_paths: Sequence[str],
    engine: AnomalyEngine,
    machines: Iterable[str] | None,
    normal_label: str,
) -> Tuple[DefaultDict[str, List[List[float]]], DefaultDict[str, List[str]]]:
    """
    Load raw row-wise feature vectors and labels grouped by machine id.

    The function expects the CSV header to contain at least the following
    columns:

      - "machine" (machine identifier, e.g. 1, 2, 3)
      - "AnomalyLabel" (scripted ground truth label)
      - one column for each feature name used by the model

    Rows are filtered by the optional set of machine ids if provided.
    """
    allowed_machines: set[str] | None = None
    if machines is not None:
        allowed_machines = {str(m) for m in machines}

    feat_by_machine: DefaultDict[str, List[List[float]]] = defaultdict(list)
    label_by_machine: DefaultDict[str, List[str]] = defaultdict(list)

    feature_names = list(engine.features)

    for path in csv_paths:
        with open(path, "r", newline="") as f:
            reader = csv.reader(f)
            try:
                header = next(reader)
            except StopIteration:
                continue

            col_index: Dict[str, int] = {name: i for i, name in enumerate(header)}
            if "machine" not in col_index:
                raise ValueError(f"CSV file {path} is missing 'machine' column")
            if "AnomalyLabel" not in col_index:
                raise ValueError(f"CSV file {path} is missing 'AnomalyLabel' column")

            missing_feats = [feat for feat in feature_names if feat not in col_index]
            if missing_feats:
                raise ValueError(
                    f"CSV file {path} is missing required feature columns: {missing_feats}"
                )

            m_idx = col_index["machine"]
            label_idx = col_index["AnomalyLabel"]
            feat_idx = [col_index[f] for f in feature_names]

            for row in reader:
                if not row:
                    continue
                if len(row) <= max(label_idx, m_idx, max(feat_idx)):
                    continue

                machine_id = row[m_idx].strip()
                if allowed_machines is not None and machine_id not in allowed_machines:
                    continue

                feat_vec = [_parse_float(row[j]) for j in feat_idx]
                label = row[label_idx].strip() or normal_label

                feat_by_machine[machine_id].append(feat_vec)
                label_by_machine[machine_id].append(label)

    return feat_by_machine, label_by_machine


def _build_windows(
    feat_by_machine: DefaultDict[str, List[List[float]]],
    label_by_machine: DefaultDict[str, List[str]],
    seq_len: int,
    normal_label: str,
) -> Tuple[List[str], List[np.ndarray]]:
    """
    Build fixed-length windows and assign a single label to each window.

    Windows are created separately per machine using a sliding window of
    length seq_len with stride 1. The label for a window is chosen as:

      - normal_label if all rows inside the window are normal_label,
      - the unique non-normal AnomalyLabel if exactly one is present,
      - "mixed" if multiple distinct non-normal labels are present.

    Windows labelled "mixed" are retained but can be excluded from metrics
    if desired to avoid ambiguity around overlapping scenarios.
    """
    window_labels: List[str] = []
    window_features: List[np.ndarray] = []

    for machine_id, feats in feat_by_machine.items():
        labels = label_by_machine[machine_id]
        if len(feats) != len(labels):
            raise ValueError(
                f"Feature and label length mismatch for machine {machine_id}: "
                f"{len(feats)} features vs {len(labels)} labels"
            )

        n_rows = len(feats)
        if n_rows < seq_len:
            continue

        for start in range(0, n_rows - seq_len + 1):
            end = start + seq_len
            win_feats = np.asarray(feats[start:end], dtype=np.float32)
            win_labels = labels[start:end]

            non_normal = {lab for lab in win_labels if lab != normal_label}
            if not non_normal:
                w_label = normal_label
            elif len(non_normal) == 1:
                w_label = next(iter(non_normal))
            else:
                w_label = "mixed"

            window_labels.append(w_label)
            window_features.append(win_feats)

    return window_labels, window_features


def _score_windows(
    engine: AnomalyEngine,
    labels: List[str],
    windows: List[np.ndarray],
    normal_label: str,
) -> Tuple[List[str], List[int]]:
    """
    Run the anomaly engine on each window and collect binary predictions.

    The engine is evaluated on each window using its stored feature ordering
    and scaler statistics. The function returns two aligned lists:

      - cleaned_labels: window labels with any 'mixed' windows removed
      - y_pred: binary anomaly predictions (1 for anomaly, 0 for normal)

    Windows labelled "mixed" are ignored to keep the metrics interpretable.
    """
    cleaned_labels: List[str] = []
    y_pred: List[int] = []

    f_order = list(engine.features)

    for label, win in zip(labels, windows):
        if label == "mixed":
            continue

        samples = [
            {fname: float(val) for fname, val in zip(f_order, row)}
            for row in win
        ]
        result = engine.score_batch(samples)
        cleaned_labels.append(label)
        y_pred.append(1 if result["anomaly"] else 0)

    return cleaned_labels, y_pred


def _compute_binary_metrics(y_true: List[int], y_pred: List[int]) -> Dict[str, float]:
    """
    Compute precision, recall and F1 for a binary classification problem.

    The input lists must be aligned and contain 0/1 values. All metrics are
    returned as floats in the range [0.0, 1.0]. If a denominator is zero for
    a given metric the function returns 0.0 for that metric.
    """
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have the same length")

    tp = 0
    fp = 0
    fn = 0

    for t, p in zip(y_true, y_pred):
        if t == 1 and p == 1:
            tp += 1
        elif t == 0 and p == 1:
            fp += 1
        elif t == 1 and p == 0:
            fn += 1

    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2.0 * precision * recall, precision + recall)

    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "tp": float(tp),
        "fp": float(fp),
        "fn": float(fn),
    }


def main() -> None:
    """
    Entry point that wires together CSV loading, window building, scoring
    and metric computation, then prints a human-readable summary.

    The script can be executed inside the insight container as a Python
    module. Typical usage is:

      python -m training.eval_hist --csv data/hist.csv --machines 1 2 3

    The sequence length defaults to the model's configured seq_len unless
    explicitly overridden.
    """
    parser = argparse.ArgumentParser(
        description="Offline evaluation of LSTM autoencoder on historical CSV data"
    )
    parser.add_argument(
        "--csv",
        nargs="+",
        required=True,
        help="One or more history CSV files to evaluate",
    )
    parser.add_argument(
        "--machines",
        type=int,
        nargs="*",
        help="Optional list of machine ids to include (matches 'machine' column)",
    )
    parser.add_argument(
        "--seq-len",
        type=int,
        default=None,
        help="Sequence length for windows; defaults to model seq_len if omitted",
    )
    parser.add_argument(
        "--normal-label",
        type=str,
        default="normal",
        help="Ground truth label used for normal operation",
    )
    args = parser.parse_args()

    engine = AnomalyEngine()
    seq_len = args.seq_len or engine.seq_len

    machine_filter = None
    if args.machines:
        machine_filter = [str(m) for m in args.machines]

    feats, labels = _load_per_machine_sequences(
        csv_paths=args.csv,
        engine=engine,
        machines=machine_filter,
        normal_label=args.normal_label,
    )

    window_labels, window_features = _build_windows(
        feat_by_machine=feats,
        label_by_machine=labels,
        seq_len=seq_len,
        normal_label=args.normal_label,
    )

    if not window_labels:
        print("No windows were built; check CSV paths, machines and seq_len.")
        return

    cleaned_labels, y_pred = _score_windows(
        engine=engine,
        labels=window_labels,
        windows=window_features,
        normal_label=args.normal_label,
    )

    if not cleaned_labels:
        print("All windows were labelled 'mixed'; nothing to evaluate.")
        return

    label_counts = Counter(cleaned_labels)
    print("Total evaluated windows:", len(cleaned_labels))
    print("Window label distribution:")
    for label, count in sorted(label_counts.items()):
        print(f"  {label}: {count}")

    y_true_any = [1 if lab != args.normal_label else 0 for lab in cleaned_labels]
    overall_metrics = _compute_binary_metrics(y_true_any, y_pred)
    print()
    print("Overall anomaly detection (any non-normal vs normal):")
    print(
        f"  precision={overall_metrics['precision']:.3f} "
        f"recall={overall_metrics['recall']:.3f} "
        f"f1={overall_metrics['f1']:.3f} "
        f"(tp={int(overall_metrics['tp'])}, fp={int(overall_metrics['fp'])}, fn={int(overall_metrics['fn'])})"
    )

    distinct_labels = sorted(
        lab for lab in label_counts.keys() if lab != args.normal_label
    )

    if distinct_labels:
        print()
        print("Per-scenario metrics (scenario vs normal):")

    for scen in distinct_labels:
        idx = [
            i
            for i, lab in enumerate(cleaned_labels)
            if lab == args.normal_label or lab == scen
        ]
        if not idx:
            continue

        y_true = [1 if cleaned_labels[i] == scen else 0 for i in idx]
        y_pred_sel = [y_pred[i] for i in idx]
        metrics = _compute_binary_metrics(y_true, y_pred_sel)
        print(
            f"  {scen}: "
            f"precision={metrics['precision']:.3f} "
            f"recall={metrics['recall']:.3f} "
            f"f1={metrics['f1']:.3f} "
            f"(tp={int(metrics['tp'])}, fp={int(metrics['fp'])}, fn={int(metrics['fn'])})"
        )


if __name__ == "__main__":
    main()
