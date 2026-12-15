import math
from typing import Dict, Any

import torch
import torch.nn as nn
from torch.nn.utils.rnn import pack_padded_sequence, pad_packed_sequence


def masked_mean_max_pool(x: torch.Tensor, padding_mask: torch.Tensor) -> torch.Tensor:
    """
    Pool temporal features over valid (non-padded) frames.
    x: (B, T, D), padding_mask: (B, T) where True = valid frame, False = padded.
    Returns (B, 2 * D).
    """
    mask_f = padding_mask.unsqueeze(-1).to(x.dtype)  # (B, T, 1)
    lengths = mask_f.sum(dim=1).clamp(min=1.0)  # (B, 1)
    mean_pool = (x * mask_f).sum(dim=1) / lengths

    neg_inf = torch.finfo(x.dtype).min
    x_masked = x.masked_fill(~padding_mask.unsqueeze(-1), neg_inf)
    max_pool = x_masked.max(dim=1).values
    # Guard if an entire sequence were somehow masked
    max_pool = torch.where(lengths > 0, max_pool, torch.zeros_like(max_pool))
    return torch.cat([mean_pool, max_pool], dim=-1)


class PooledTemporalMLP(nn.Module):
    """Simple baseline: masked mean+max+std temporal pooling followed by an MLP."""

    def __init__(
        self,
        input_dim: int,
        num_classes: int,
        hidden_dim: int = 128,
        dropout: float = 0.35,
    ):
        super().__init__()
        self.net = nn.Sequential(
            nn.LayerNorm(input_dim * 3),
            nn.Dropout(dropout),
            nn.Linear(input_dim * 3, hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, num_classes),
        )

    def forward(self, x: torch.Tensor, lengths: torch.Tensor, padding_mask: torch.Tensor) -> torch.Tensor:
        mask_f = padding_mask.unsqueeze(-1).to(x.dtype)
        denom = mask_f.sum(dim=1).clamp(min=1.0)
        mean_pool = (x * mask_f).sum(dim=1) / denom

        diff_sq = ((x - mean_pool.unsqueeze(1)) ** 2) * mask_f
        std_pool = torch.sqrt(diff_sq.sum(dim=1) / denom + 1e-6)

        neg_inf = torch.finfo(x.dtype).min
        max_pool = x.masked_fill(~padding_mask.unsqueeze(-1), neg_inf).max(dim=1).values

        pooled = torch.cat([mean_pool, max_pool, std_pool], dim=-1)
        return self.net(pooled)


class CompactBiGRU(nn.Module):
    """Compact recurrent baseline: input projection + 2-layer BiGRU + masked mean/max pooling."""

    def __init__(
        self,
        input_dim: int,
        num_classes: int,
        hidden_dim: int = 96,
        num_layers: int = 2,
        dropout: float = 0.35,
    ):
        super().__init__()
        self.proj = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
        )
        self.gru = nn.GRU(
            input_size=hidden_dim,
            hidden_size=hidden_dim,
            num_layers=num_layers,
            batch_first=True,
            bidirectional=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.head = nn.Sequential(
            nn.LayerNorm(hidden_dim * 4),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim * 4, num_classes),
        )

    def forward(self, x: torch.Tensor, lengths: torch.Tensor, padding_mask: torch.Tensor) -> torch.Tensor:
        h = self.proj(x)
        packed = pack_padded_sequence(
            h,
            lengths.detach().cpu().clamp(min=1),
            batch_first=True,
            enforce_sorted=False,
        )
        packed_out, _ = self.gru(packed)
        out, _ = pad_packed_sequence(packed_out, batch_first=True, total_length=x.size(1))
        pooled = masked_mean_max_pool(out, padding_mask)
        return self.head(pooled)


class SinusoidalPositionalEncoding(nn.Module):
    def __init__(self, d_model: int, max_len: int = 1024):
        super().__init__()
        pe = torch.zeros(max_len, d_model)
        position = torch.arange(0, max_len, dtype=torch.float32).unsqueeze(1)
        div_term = torch.exp(torch.arange(0, d_model, 2, dtype=torch.float32) * (-math.log(10000.0) / d_model))
        pe[:, 0::2] = torch.sin(position * div_term)
        pe[:, 1::2] = torch.cos(position * div_term[: d_model // 2])
        self.register_buffer("pe", pe.unsqueeze(0), persistent=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        seq_len = x.size(1)
        return x + self.pe[:, :seq_len, :]


class CompactTemporalTransformer(nn.Module):
    """Compact temporal Transformer encoder with positional encoding and padding mask."""

    def __init__(
        self,
        input_dim: int,
        num_classes: int,
        d_model: int = 96,
        nhead: int = 4,
        num_layers: int = 2,
        dropout: float = 0.35,
    ):
        super().__init__()
        self.proj = nn.Sequential(
            nn.Linear(input_dim, d_model),
            nn.LayerNorm(d_model),
            nn.GELU(),
            nn.Dropout(dropout),
        )
        self.pos_enc = SinusoidalPositionalEncoding(d_model=d_model, max_len=1024)
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=nhead,
            dim_feedforward=d_model * 2,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(encoder_layer, num_layers=num_layers)
        self.head = nn.Sequential(
            nn.LayerNorm(d_model * 2),
            nn.Dropout(dropout),
            nn.Linear(d_model * 2, num_classes),
        )

    def forward(self, x: torch.Tensor, lengths: torch.Tensor, padding_mask: torch.Tensor) -> torch.Tensor:
        h = self.pos_enc(self.proj(x))
        # TransformerEncoder expects src_key_padding_mask where True = PAD (ignored)
        key_padding_mask = ~padding_mask
        encoded = self.encoder(h, src_key_padding_mask=key_padding_mask)
        pooled = masked_mean_max_pool(encoded, padding_mask)
        return self.head(pooled)


def build_model(arch: str, input_dim: int, num_classes: int, dropout: float = 0.35) -> nn.Module:
    if arch == "pooled_mlp":
        return PooledTemporalMLP(input_dim=input_dim, num_classes=num_classes, hidden_dim=128, dropout=dropout)
    if arch == "bigru":
        return CompactBiGRU(input_dim=input_dim, num_classes=num_classes, hidden_dim=96, num_layers=2, dropout=dropout)
    if arch == "transformer":
        return CompactTemporalTransformer(
            input_dim=input_dim,
            num_classes=num_classes,
            d_model=96,
            nhead=4,
            num_layers=2,
            dropout=dropout,
        )
    raise ValueError(f"Unknown architecture: {arch}")


def get_model_config(arch: str, input_dim: int, num_classes: int, dropout: float = 0.35) -> Dict[str, Any]:
    return {
        "arch": arch,
        "input_dim": input_dim,
        "num_classes": num_classes,
        "dropout": dropout,
    }
