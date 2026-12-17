import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from ml.evaluation.metrics import compute_classification_metrics
from ml.evaluation.wer import compute_sequence_metrics
from ml.features.preprocessing import FEATURE_DIM, FEATURE_SCHEMA_VERSION, apply_normalizer, fit_normalizer, save_normalizer_stats
from ml.models.classifiers import build_model, get_model_config
from ml.models.ctc import ContinuousGlossCTC, greedy_ctc_decode
from ml.training.dataset import (
    LandmarkSequenceDataset,
    augment_training_sequence,
    collate_padded_sequences,
    load_raw_sequences_for_rows,
)
from ml.training.train import count_parameters, set_seed


class CTCGlossDataset(Dataset):
    def __init__(
        self,
        rows: List[Dict[str, Any]],
        features_dir: Path,
        norm_stats: Dict[str, Any],
        gloss_to_id: Dict[str, int],
        augment: bool = False,
        seed: int = 42,
    ):
        self.rows = rows
        self.norm_stats = norm_stats
        self.augment = augment
        self.rng = np.random.default_rng(seed)
        self.sequences: List[np.ndarray] = []
        self.targets: List[List[int]] = []
        self.gloss_lists: List[List[str]] = []

        for r in rows:
            npz_path = features_dir / "clips" / f"{r['clip_id']}.npz"
            with np.load(npz_path, allow_pickle=False) as data:
                feats = data["features"].astype(np.float32)
            toks = [t for t in (r.get("gloss") or "").strip().split() if t]
            ids = [gloss_to_id.get(t, gloss_to_id["<unk>"]) for t in toks]
            self.sequences.append(feats)
            self.targets.append(ids)
            self.gloss_lists.append(toks)

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, torch.Tensor, List[str]]:
        seq = apply_normalizer(self.sequences[idx], self.norm_stats)
        if self.augment:
            seq = augment_training_sequence(seq, self.rng)
        return (
            torch.from_numpy(seq),
            torch.tensor(self.targets[idx], dtype=torch.long),
            self.gloss_lists[idx],
        )


def collate_ctc_batch(batch):
    seqs, targets, gloss_lists = zip(*batch)
    lengths = torch.tensor([s.size(0) for s in seqs], dtype=torch.long)
    target_lengths = torch.tensor([t.size(0) for t in targets], dtype=torch.long)
    max_len = int(lengths.max().item())
    dim = seqs[0].size(1)

    x = torch.zeros((len(seqs), max_len, dim), dtype=torch.float32)
    for i, s in enumerate(seqs):
        x[i, : s.size(0), :] = s
    flat_targets = torch.cat(targets, dim=0)
    return x, lengths, flat_targets, target_lengths, list(gloss_lists)


def train_full_classifier(
    splits_data: Dict[str, Any],
    features_dir: Path,
    artifacts_dir: Path,
    norm_stats: Dict[str, Any],
    device: torch.device,
    seed: int = 42,
    epochs: int = 90,
    batch_size: int = 16,
) -> Dict[str, Any]:
    set_seed(seed)
    assignments = splits_data["assignments"]
    id_to_label = splits_data["id_to_label"]
    label_to_id = splits_data["label_to_id"]
    num_classes = len(label_to_id)

    train_rows = [r for r in assignments if r["split"] == "train"]
    val_rows = [r for r in assignments if r["split"] == "val"]
    test_rows = [r for r in assignments if r["split"] == "test"]

    train_ds = LandmarkSequenceDataset(train_rows, features_dir, norm_stats, augment=True, seed=seed)
    val_ds = LandmarkSequenceDataset(val_rows, features_dir, norm_stats, augment=False, seed=seed)
    test_ds = LandmarkSequenceDataset(test_rows, features_dir, norm_stats, augment=False, seed=seed)

    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, collate_fn=collate_padded_sequences)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, collate_fn=collate_padded_sequences)
    test_loader = DataLoader(test_ds, batch_size=batch_size, shuffle=False, collate_fn=collate_padded_sequences)

    model = build_model("transformer", input_dim=FEATURE_DIM, num_classes=num_classes, dropout=0.3).to(device)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-2)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)

    best_val_acc = -1.0
    best_state = None
    best_epoch = 0
    no_improve = 0

    t0 = time.perf_counter()
    for epoch in range(1, epochs + 1):
        model.train()
        for x, lengths, mask, y in train_loader:
            x, lengths, mask, y = x.to(device), lengths.to(device), mask.to(device), y.to(device)
            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(x, lengths, mask), y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
        scheduler.step()

        model.eval()
        yt, yp = [], []
        with torch.no_grad():
            for x, lengths, mask, y in val_loader:
                logits = model(x.to(device), lengths.to(device), mask.to(device))
                yt.extend(y.tolist())
                yp.extend(logits.argmax(dim=-1).cpu().tolist())
        val_acc = float(np.mean(np.array(yt) == np.array(yp)))
        if val_acc > best_val_acc:
            best_val_acc = val_acc
            best_epoch = epoch
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= 20:
                break

    train_sec = round(time.perf_counter() - t0, 3)
    peak_vram = round(torch.cuda.max_memory_allocated(device) / (1024 * 1024), 3) if device.type == "cuda" else 0.0
    if best_state is not None:
        model.load_state_dict(best_state)

    # Evaluate on test set (top-1 & top-5)
    model.eval()
    yt, yp, top5_hits = [], [], 0
    with torch.no_grad():
        for x, lengths, mask, y in test_loader:
            logits = model(x.to(device), lengths.to(device), mask.to(device))
            probs = logits.cpu()
            yt.extend(y.tolist())
            yp.extend(probs.argmax(dim=-1).tolist())
            top5 = probs.topk(min(5, num_classes), dim=-1).indices
            for yi, t5 in zip(y.tolist(), top5.tolist()):
                if yi in t5:
                    top5_hits += 1

    test_metrics = compute_classification_metrics(yt, yp, num_classes, id_to_label)
    test_metrics["top5_accuracy"] = round(top5_hits / max(1, len(yt)), 4)

    model_dir = artifacts_dir / "models" / "isl_full_v1"
    model_dir.mkdir(parents=True, exist_ok=True)
    cfg = get_model_config("transformer", FEATURE_DIM, num_classes, dropout=0.3)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "model_config": cfg,
            "extractor_version": "holistic_v1_374d",
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
        },
        model_dir / "model.pt",
    )
    (model_dir / "label_map.json").write_text(
        json.dumps({"label_to_id": label_to_id, "id_to_label": id_to_label}, indent=2),
        encoding="utf-8",
    )
    save_normalizer_stats(norm_stats, model_dir / "normalization_stats.json")
    (model_dir / "rejection_policy.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "rejection_validated": False,
                "validation_status": "unvalidated",
                "raw_softmax_disclaimer": "Raw softmax scores are not calibrated probabilities of correctness.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    summary = {
        "num_classes": num_classes,
        "param_count": count_parameters(model),
        "best_epoch": best_epoch,
        "best_val_accuracy": round(best_val_acc, 4),
        "train_duration_sec": train_sec,
        "peak_vram_mb": peak_vram,
        "test_accuracy": test_metrics["accuracy"],
        "test_top5_accuracy": test_metrics["top5_accuracy"],
        "test_macro_f1": test_metrics["macro_f1"],
        "test_sample_count": test_metrics["sample_count"],
    }
    (model_dir / "model_metadata.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def train_ctc_gloss_model(
    splits_data: Dict[str, Any],
    features_dir: Path,
    artifacts_dir: Path,
    norm_stats: Dict[str, Any],
    device: torch.device,
    seed: int = 42,
    epochs: int = 100,
    batch_size: int = 16,
) -> Dict[str, Any]:
    set_seed(seed)
    assignments = splits_data["assignments"]
    gloss_to_id = splits_data["gloss_to_id"]
    id_to_gloss = splits_data["id_to_gloss"]
    vocab_size = len(gloss_to_id)

    train_rows = [r for r in assignments if r["split"] == "train"]
    val_rows = [r for r in assignments if r["split"] == "val"]
    test_rows = [r for r in assignments if r["split"] == "test"]

    train_ds = CTCGlossDataset(train_rows, features_dir, norm_stats, gloss_to_id, augment=True, seed=seed)
    val_ds = CTCGlossDataset(val_rows, features_dir, norm_stats, gloss_to_id, augment=False, seed=seed)
    test_ds = CTCGlossDataset(test_rows, features_dir, norm_stats, gloss_to_id, augment=False, seed=seed)

    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, collate_fn=collate_ctc_batch)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, collate_fn=collate_ctc_batch)
    test_loader = DataLoader(test_ds, batch_size=batch_size, shuffle=False, collate_fn=collate_ctc_batch)

    model = ContinuousGlossCTC(input_dim=FEATURE_DIM, vocab_size=vocab_size, hidden_dim=160, num_layers=2, dropout=0.3).to(device)
    ctc_loss_fn = nn.CTCLoss(blank=0, zero_infinity=True)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1.5e-3, weight_decay=1e-2)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)

    best_val_wer = float("inf")
    best_state = None
    best_epoch = 0
    no_improve = 0

    t0 = time.perf_counter()
    for epoch in range(1, epochs + 1):
        model.train()
        for x, lengths, flat_targets, target_lengths, _gloss in train_loader:
            x, lengths = x.to(device), lengths.to(device)
            flat_targets, target_lengths = flat_targets.to(device), target_lengths.to(device)
            optimizer.zero_grad(set_to_none=True)
            logits = model(x, lengths)  # (B, T, V)
            log_probs = F.log_softmax(logits, dim=-1).transpose(0, 1)  # (T, B, V)
            loss = ctc_loss_fn(log_probs, flat_targets, lengths, target_lengths)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
        scheduler.step()

        model.eval()
        refs, hyps = [], []
        with torch.no_grad():
            for x, lengths, _ft, _tl, gloss_lists in val_loader:
                logits = model(x.to(device), lengths.to(device))
                hyps.extend(greedy_ctc_decode(logits, lengths, id_to_gloss))
                refs.extend(gloss_lists)
        val_wer = compute_sequence_metrics(refs, hyps)["wer"]
        if val_wer < best_val_wer:
            best_val_wer = val_wer
            best_epoch = epoch
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= 25:
                break

    train_sec = round(time.perf_counter() - t0, 3)
    peak_vram = round(torch.cuda.max_memory_allocated(device) / (1024 * 1024), 3) if device.type == "cuda" else 0.0
    if best_state is not None:
        model.load_state_dict(best_state)

    model.eval()
    test_refs, test_hyps = [], []
    with torch.no_grad():
        for x, lengths, _ft, _tl, gloss_lists in test_loader:
            logits = model(x.to(device), lengths.to(device))
            test_hyps.extend(greedy_ctc_decode(logits, lengths, id_to_gloss))
            test_refs.extend(gloss_lists)
    test_seq_metrics = compute_sequence_metrics(test_refs, test_hyps)

    ctc_dir = artifacts_dir / "models" / "isl_ctc_v1"
    ctc_dir.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "model_config": {
                "arch": "bigru_ctc",
                "input_dim": FEATURE_DIM,
                "vocab_size": vocab_size,
                "hidden_dim": 160,
                "num_layers": 2,
                "dropout": 0.3,
            },
            "extractor_version": "holistic_v1_374d",
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
        },
        ctc_dir / "model.pt",
    )
    (ctc_dir / "gloss_vocab.json").write_text(
        json.dumps({"gloss_to_id": gloss_to_id, "id_to_gloss": id_to_gloss}, indent=2),
        encoding="utf-8",
    )
    save_normalizer_stats(norm_stats, ctc_dir / "normalization_stats.json")

    summary = {
        "vocab_size": vocab_size,
        "param_count": count_parameters(model),
        "best_epoch": best_epoch,
        "best_val_wer": round(best_val_wer, 4),
        "train_duration_sec": train_sec,
        "peak_vram_mb": peak_vram,
        "test_wer": test_seq_metrics["wer"],
        "test_exact_sequence_match": test_seq_metrics["exact_sequence_match"],
        "test_sample_count": test_seq_metrics["sample_count"],
        "sample_predictions": [
            {"ref": " ".join(r), "hyp": " ".join(h)}
            for r, h in list(zip(test_refs, test_hyps))[:10]
        ],
    }
    (ctc_dir / "model_metadata.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    splits_path = repo_root / "data" / "splits" / "isl_cslrt_full_v1" / "splits.json"
    features_dir = repo_root / "data" / "processed" / "isl_cslrt_features_v1"
    artifacts_dir = repo_root / "artifacts"

    splits_data = json.loads(splits_path.read_text(encoding="utf-8"))
    train_rows = [r for r in splits_data["assignments"] if r["split"] == "train"]
    train_raw = load_raw_sequences_for_rows(train_rows, features_dir)
    norm_stats = fit_normalizer(train_raw)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    clf_summary = train_full_classifier(splits_data, features_dir, artifacts_dir, norm_stats, device)
    ctc_summary = train_ctc_gloss_model(splits_data, features_dir, artifacts_dir, norm_stats, device)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "device": str(device),
        "cuda_device_name": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
        "full_98class_classifier": clf_summary,
        "continuous_ctc_gloss_recognizer": ctc_summary,
    }
    metrics_dir = artifacts_dir / "metrics" / "isl_full_v1"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    (metrics_dir / "evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
