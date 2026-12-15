import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from torch.utils.data import Dataset

from ml.features.preprocessing import FEATURE_DIM, apply_normalizer


def augment_training_sequence(seq: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """
    Apply lightweight temporal & noise augmentation ONLY on training sequences.
    Preserves the tail 17 handedness/mask dimensions.
    """
    T, D = seq.shape
    cont_end = D - 17

    # 1. Temporal speed jitter (0.85x .. 1.15x) via linear resampling
    if T >= 10:
        scale = float(rng.uniform(0.85, 1.15))
        new_T = max(8, int(round(T * scale)))
        src_idx = np.linspace(0, T - 1, num=new_T, dtype=np.float32)
        lo = np.floor(src_idx).astype(np.int64)
        hi = np.minimum(lo + 1, T - 1)
        alpha = (src_idx - lo)[:, None]
        resampled = (1.0 - alpha) * seq[lo] + alpha * seq[hi]
        # Restore binary/mask tail from nearest frame
        nearest = np.round(src_idx).astype(np.int64)
        resampled[:, cont_end:] = seq[nearest, cont_end:]
    else:
        resampled = seq.copy()

    # 2. Small Gaussian jitter on continuous dims
    noise = rng.normal(0.0, 0.02, size=(resampled.shape[0], cont_end)).astype(np.float32)
    resampled[:, :cont_end] += noise

    # 3. Mild random frame dropout (zero continuous features on ~5% frames)
    if resampled.shape[0] >= 12:
        drop_mask = rng.random(resampled.shape[0]) < 0.05
        resampled[drop_mask, :cont_end] = 0.0

    return resampled.astype(np.float32)


class LandmarkSequenceDataset(Dataset):
    """Loads cached .npz landmark sequences for a given list of split rows."""

    def __init__(
        self,
        rows: List[Dict[str, Any]],
        features_dir: Path,
        norm_stats: Dict[str, Any],
        augment: bool = False,
        seed: int = 42,
    ):
        self.rows = rows
        self.features_dir = features_dir
        self.norm_stats = norm_stats
        self.augment = augment
        self.rng = np.random.default_rng(seed)

        self.raw_sequences: List[np.ndarray] = []
        self.labels: List[int] = []
        for row in rows:
            npz_path = features_dir / "clips" / f"{row['clip_id']}.npz"
            with np.load(npz_path, allow_pickle=False) as data:
                feats = data["features"].astype(np.float32)
            self.raw_sequences.append(feats)
            self.labels.append(int(row["label_id"]))

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, int]:
        seq = self.raw_sequences[idx]
        normed = apply_normalizer(seq, self.norm_stats)
        if self.augment:
            normed = augment_training_sequence(normed, self.rng)
        return torch.from_numpy(normed), self.labels[idx]


def collate_padded_sequences(
    batch: List[Tuple[torch.Tensor, int]],
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """
    Pad variable-length sequences to max T in batch.
    Returns:
      x: (B, T_max, D)
      lengths: (B,)
      padding_mask: (B, T_max) bool where True = valid frame
      y: (B,) long
    """
    seqs, labels = zip(*batch)
    lengths = torch.tensor([s.size(0) for s in seqs], dtype=torch.long)
    max_len = int(lengths.max().item())
    dim = seqs[0].size(1) if seqs else FEATURE_DIM

    x = torch.zeros((len(seqs), max_len, dim), dtype=torch.float32)
    padding_mask = torch.zeros((len(seqs), max_len), dtype=torch.bool)
    for i, s in enumerate(seqs):
        t = s.size(0)
        x[i, :t, :] = s
        padding_mask[i, :t] = True

    y = torch.tensor(labels, dtype=torch.long)
    return x, lengths, padding_mask, y


def load_raw_sequences_for_rows(rows: List[Dict[str, Any]], features_dir: Path) -> List[np.ndarray]:
    seqs = []
    for row in rows:
        npz_path = features_dir / "clips" / f"{row['clip_id']}.npz"
        with np.load(npz_path, allow_pickle=False) as data:
            seqs.append(data["features"].astype(np.float32))
    return seqs
