import argparse, json
from pathlib import Path
import numpy as np
import torch
from torch.utils.data import DataLoader, TensorDataset, random_split
import torch.nn as nn
from sklearn.preprocessing import StandardScaler

from config import PATHS, ModelConfig, FEATURES
from data_sim.synth import synth_dataset
from model.lstm_autoencoder import LSTMAutoencoder

def compute_threshold(recon_errs: np.ndarray, quantile: float = 0.995) -> float:
    # Percentile-based thresholding is common for AE reconstruction errors. (Ref) :contentReference[oaicite:5]{index=5}
    return float(np.quantile(recon_errs, quantile))

def main(args):
    cfg = ModelConfig(seq_len=args.seq_len, hidden=args.hidden, latent=args.latent, layers=args.layers, dropout=args.dropout)

    # 1) Build synthetic dataset
    train_win, val_win = synth_dataset(n_steps=args.samples, seq_len=cfg.seq_len, val_frac=0.1, seed=args.seed)

    # 2) Fit scaler on training windows (feature-wise)
    T, F = cfg.seq_len, len(FEATURES)
    train_flat = train_win.reshape(-1, F)
    scaler = StandardScaler().fit(train_flat)
    def scale(w):
        s = scaler.transform(w.reshape(-1, F)).reshape(-1, T, F)
        return s.astype(np.float32)

    Xtr = scale(train_win); Xval = scale(val_win)

    # 3) Torch datasets
    tr = torch.tensor(Xtr)
    va = torch.tensor(Xval)
    tr_ds = TensorDataset(tr, tr)  # AE target = input
    va_ds = TensorDataset(va, va)

    # 4) Model/opt
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = LSTMAutoencoder(n_features=F, hidden=cfg.hidden, latent=cfg.latent, layers=cfg.layers, dropout=cfg.dropout).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    crit = nn.MSELoss()

    tr_loader = DataLoader(tr_ds, batch_size=args.batch, shuffle=True, drop_last=True)
    va_loader = DataLoader(va_ds, batch_size=args.batch, shuffle=False, drop_last=False)

    # 5) Train
    best = 1e9
    for epoch in range(1, args.epochs+1):
        model.train(); loss_sum = 0.0
        for xb, yb in tr_loader:
            xb = xb.to(device); yb = yb.to(device)
            opt.zero_grad()
            recon = model(xb)
            loss = crit(recon, yb)
            loss.backward()
            opt.step()
            loss_sum += loss.item()*xb.size(0)

        model.eval(); val_sum = 0.0
        with torch.no_grad():
            for xb, yb in va_loader:
                xb = xb.to(device); yb = yb.to(device)
                recon = model(xb)
                val_sum += crit(recon, yb).item()*xb.size(0)
        avg_tr = loss_sum/len(tr_ds); avg_va = val_sum/len(va_ds)
        print(f"[{epoch}/{args.epochs}] train={avg_tr:.6f} val={avg_va:.6f}")

        if avg_va < best:
            best = avg_va
            torch.save(model.state_dict(), PATHS.models / "lstm_ae.pt")

    # 6) Calibrate threshold on validation reconstruction error
    model.load_state_dict(torch.load(PATHS.models / "lstm_ae.pt", map_location=device))
    model.eval()
    with torch.no_grad():
        xb = torch.tensor(Xval).to(device)
        recon = model(xb).cpu().numpy()
    errs = ((recon - Xval)**2).mean(axis=(1,2))  # MSE per window
    thr = compute_threshold(errs, quantile=args.quantile)
    print(f"Calibrated threshold (q={args.quantile}): {thr:.6f}")

    # 7) Persist artifacts
    (PATHS.artifacts / "scaler_mean.npy").write_bytes(scaler.mean_.astype(np.float32).tobytes())
    (PATHS.artifacts / "scaler_std.npy").write_bytes(scaler.scale_.astype(np.float32).tobytes())
    meta = {
        "features": FEATURES,
        "seq_len": cfg.seq_len,
        "hidden": cfg.hidden,
        "latent": cfg.latent,
        "layers": cfg.layers,
        "dropout": cfg.dropout,
        "threshold_mse": thr,
        "val_mse_mean": float(errs.mean()),
        "val_mse_std": float(errs.std())
    }
    (PATHS.artifacts / "meta.json").write_text(json.dumps(meta, indent=2))
    print("Saved model and artifacts.")

    # (Optional) ONNX export hook (see PyTorch→ONNX guides). :contentReference[oaicite:6]{index=6}
    if args.export_onnx:
        model_cpu = LSTMAutoencoder(n_features=F, hidden=cfg.hidden, latent=cfg.latent, layers=cfg.layers, dropout=cfg.dropout)
        model_cpu.load_state_dict(torch.load(PATHS.models / "lstm_ae.pt", map_location="cpu"))
        model_cpu.eval()
        dummy = torch.zeros(1, cfg.seq_len, F, dtype=torch.float32)
        torch.onnx.export(model_cpu, dummy, PATHS.models / "lstm_ae.onnx",
                          input_names=["x"], output_names=["recon"],
                          dynamic_axes={"x": {0: "batch"}, "recon": {0: "batch"}},
                          opset_version=17)
        print("Exported ONNX to models/lstm_ae.onnx")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--epochs", type=int, default=8)
    p.add_argument("--samples", type=int, default=20000, help="total timesteps for synthetic series")
    p.add_argument("--seq-len", type=int, default=60)
    p.add_argument("--hidden", type=int, default=64)
    p.add_argument("--latent", type=int, default=32)
    p.add_argument("--layers", type=int, default=1)
    p.add_argument("--dropout", type=float, default=0.0)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--quantile", type=float, default=0.995)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--export-onnx", action="store_true")
    main(p.parse_args())
