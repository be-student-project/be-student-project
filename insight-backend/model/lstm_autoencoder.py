import torch
import torch.nn as nn

class LSTMAutoencoder(nn.Module):
    """
    Encoder: LSTM -> take final hidden state (b, hidden)
    Map to latent (b, latent), then to initial decoder hidden/cell (b, hidden)
    Decoder: LSTM unrolls seq_len steps from zero-input, reconstructing sequence
    Head: linear -> features
    """
    def __init__(self, n_features: int, hidden: int = 64, latent: int = 32, layers: int = 1, dropout: float = 0.0):
        super().__init__()
        self.n_features = n_features
        self.hidden = hidden
        self.latent = latent
        self.layers = layers

        self.encoder = nn.LSTM(input_size=n_features, hidden_size=hidden, num_layers=layers,
                               batch_first=True, dropout=dropout if layers > 1 else 0.0)
        self.to_latent = nn.Sequential(
            nn.Linear(hidden, latent),
            nn.ReLU(),
        )
        self.from_latent = nn.Sequential(
            nn.Linear(latent, hidden),
            nn.Tanh(),
        )
        self.decoder = nn.LSTM(input_size=n_features, hidden_size=hidden, num_layers=layers,
                               batch_first=True, dropout=dropout if layers > 1 else 0.0)
        self.out = nn.Linear(hidden, n_features)

    def forward(self, x):
        # x: (b, seq, feat)
        _, (h, c) = self.encoder(x)            # h: (layers, b, hidden)
        h0 = self.from_latent(self.to_latent(h[-1]))  # (b, hidden)
        c0 = torch.zeros_like(h0)
        h0 = h0.unsqueeze(0).repeat(self.layers, 1, 1)
        c0 = c0.unsqueeze(0).repeat(self.layers, 1, 1)

        # zero (or teacher-forced) inputs to decoder
        dec_in = torch.zeros_like(x)
        dec_out, _ = self.decoder(dec_in, (h0, c0))   # (b, seq, hidden)
        recon = self.out(dec_out)                     # (b, seq, feat)
        return recon
