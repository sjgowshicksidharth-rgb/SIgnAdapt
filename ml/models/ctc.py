from typing import Dict, List

import torch
import torch.nn as nn
from torch.nn.utils.rnn import pack_padded_sequence, pad_packed_sequence


class ContinuousGlossCTC(nn.Module):
    """
    Continuous sign-to-gloss sequence recognizer trained with CTC loss.
    Outputs frame-level log-probabilities (T, B, vocab_size) for nn.CTCLoss(blank=0).
    """

    def __init__(
        self,
        input_dim: int,
        vocab_size: int,
        hidden_dim: int = 160,
        num_layers: int = 2,
        dropout: float = 0.3,
    ):
        super().__init__()
        self.proj = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
        )
        self.temporal_conv = nn.Sequential(
            nn.Conv1d(hidden_dim, hidden_dim, kernel_size=3, padding=1),
            nn.GELU(),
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
            nn.LayerNorm(hidden_dim * 2),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim * 2, vocab_size),
        )

    def forward(self, x: torch.Tensor, lengths: torch.Tensor) -> torch.Tensor:
        """
        x: (B, T, D), lengths: (B,)
        Returns logits of shape (B, T, vocab_size).
        """
        h = self.proj(x)
        h_conv = self.temporal_conv(h.transpose(1, 2)).transpose(1, 2)
        h = h + h_conv

        packed = pack_padded_sequence(
            h,
            lengths.detach().cpu().clamp(min=1),
            batch_first=True,
            enforce_sorted=False,
        )
        packed_out, _ = self.gru(packed)
        out, _ = pad_packed_sequence(packed_out, batch_first=True, total_length=x.size(1))
        return self.head(out)


def greedy_ctc_decode(
    logits: torch.Tensor,
    lengths: torch.Tensor,
    id_to_gloss: Dict[str, str],
    blank_id: int = 0,
) -> List[List[str]]:
    """Collapse repeated frame predictions and strip CTC blank tokens."""
    preds = logits.argmax(dim=-1).detach().cpu().tolist()
    lens = lengths.detach().cpu().tolist()
    sequences: List[List[str]] = []
    for seq_ids, seq_len in zip(preds, lens):
        collapsed: List[str] = []
        prev = None
        for idx in seq_ids[:seq_len]:
            if idx != blank_id and idx != prev:
                tok = id_to_gloss.get(str(idx), "<unk>")
                if tok not in ("<blank>", "<unk>"):
                    collapsed.append(tok)
            prev = idx
        sequences.append(collapsed)
    return sequences
