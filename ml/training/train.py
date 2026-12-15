import argparse
import hashlib
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

from ml.evaluation.metrics import compute_classification_metrics
from ml.features.preprocessing import FEATURE_DIM, FEATURE_SCHEMA_VERSION, fit_normalizer, save_normalizer_stats
from ml.models.classifiers import build_model, get_model_config
from ml.training.dataset import (
    LandmarkSequenceDataset,
    collate_padded_sequences,
    load_raw_sequences_for_rows,
)


ARCHITECTURES = ("pooled_mlp", "bigru", "transformer")


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)


def _evaluate_loader(
    model: nn.Module,
    loader: DataLoader,
    criterion: nn.Module,
    device: torch.device,
    num_classes: int,
    id_to_label: Dict[str, str],
) -> Tuple[float, Dict[str, Any]]:
    model.eval()
    total_loss = 0.0
    total_items = 0
    y_true: List[int] = []
    y_pred: List[int] = []

    with torch.no_grad():
        for x, lengths, mask, y in loader:
            x = x.to(device)
            lengths = lengths.to(device)
            mask = mask.to(device)
            y = y.to(device)
            logits = model(x, lengths, mask)
            loss = criterion(logits, y)
            bs = y.size(0)
            total_loss += float(loss.item()) * bs
            total_items += bs
            preds = logits.argmax(dim=-1)
            y_true.extend(y.cpu().tolist())
            y_pred.extend(preds.cpu().tolist())

    avg_loss = total_loss / max(1, total_items)
    metrics = compute_classification_metrics(y_true, y_pred, num_classes, id_to_label)
    return avg_loss, metrics


def _measure_latency_ms(
    model: nn.Module,
    loader: DataLoader,
    device: torch.device,
) -> float:
    model.eval()
    # Warmup
    with torch.no_grad():
        for x, lengths, mask, _y in loader:
            _ = model(x.to(device), lengths.to(device), mask.to(device))
            break
    if device.type == "cuda":
        torch.cuda.synchronize()

    times_ms: List[float] = []
    with torch.no_grad():
        for x, lengths, mask, _y in loader:
            for i in range(x.size(0)):
                xi = x[i : i + 1].to(device)
                li = lengths[i : i + 1].to(device)
                mi = mask[i : i + 1].to(device)
                t0 = time.perf_counter()
                _ = model(xi, li, mi)
                if device.type == "cuda":
                    torch.cuda.synchronize()
                times_ms.append((time.perf_counter() - t0) * 1000.0)
    return round(float(np.mean(times_ms)), 3) if times_ms else 0.0


def train_single_run(
    arch: str,
    train_rows: List[Dict[str, Any]],
    val_rows: List[Dict[str, Any]],
    features_dir: Path,
    num_classes: int,
    id_to_label: Dict[str, str],
    device: torch.device,
    seed: int,
    epochs: int = 80,
    batch_size: int = 8,
    lr: float = 1e-3,
    patience: int = 18,
    label_smoothing: float = 0.05,
) -> Dict[str, Any]:
    set_seed(seed)

    # Fit normalization ONLY on train_rows
    train_raw = load_raw_sequences_for_rows(train_rows, features_dir)
    norm_stats = fit_normalizer(train_raw)

    train_ds = LandmarkSequenceDataset(train_rows, features_dir, norm_stats, augment=True, seed=seed)
    val_ds = LandmarkSequenceDataset(val_rows, features_dir, norm_stats, augment=False, seed=seed)

    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size,
        shuffle=True,
        collate_fn=collate_padded_sequences,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=batch_size,
        shuffle=False,
        collate_fn=collate_padded_sequences,
    )

    model = build_model(arch=arch, input_dim=FEATURE_DIM, num_classes=num_classes, dropout=0.35).to(device)
    criterion = nn.CrossEntropyLoss(label_smoothing=label_smoothing)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)

    best_val_f1 = -1.0
    best_val_loss = float("inf")
    best_state: Optional[Dict[str, torch.Tensor]] = None
    best_epoch = 0
    no_improve = 0

    t_start = time.perf_counter()
    for epoch in range(1, epochs + 1):
        model.train()
        for x, lengths, mask, y in train_loader:
            x = x.to(device)
            lengths = lengths.to(device)
            mask = mask.to(device)
            y = y.to(device)

            optimizer.zero_grad(set_to_none=True)
            logits = model(x, lengths, mask)
            loss = criterion(logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()

        scheduler.step()

        val_loss, val_metrics = _evaluate_loader(model, val_loader, criterion, device, num_classes, id_to_label)
        val_f1 = val_metrics["macro_f1"]

        improved = (val_f1 > best_val_f1) or (val_f1 == best_val_f1 and val_loss < best_val_loss)
        if improved:
            best_val_f1 = val_f1
            best_val_loss = val_loss
            best_epoch = epoch
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= patience:
                break

    train_duration_sec = round(time.perf_counter() - t_start, 3)
    peak_vram_mb = (
        round(torch.cuda.max_memory_allocated(device) / (1024.0 * 1024.0), 3)
        if device.type == "cuda"
        else 0.0
    )

    if best_state is not None:
        model.load_state_dict(best_state)

    final_val_loss, final_val_metrics = _evaluate_loader(model, val_loader, criterion, device, num_classes, id_to_label)
    latency_ms = _measure_latency_ms(model, val_loader, device)

    return {
        "arch": arch,
        "model": model,
        "norm_stats": norm_stats,
        "param_count": count_parameters(model),
        "best_epoch": best_epoch,
        "epochs_ran": epoch,
        "train_duration_sec": train_duration_sec,
        "peak_vram_mb": peak_vram_mb,
        "val_loss": round(final_val_loss, 4),
        "val_metrics": final_val_metrics,
        "latency_ms_per_clip": latency_ms,
    }


def run_pilot_experiment(
    splits_path: Path,
    features_dir: Path,
    artifacts_dir: Path,
    seed: int = 42,
    smoke: bool = False,
    epochs: int = 80,
    batch_size: int = 8,
) -> Dict[str, Any]:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    splits_bytes = splits_path.read_bytes()
    dataset_fingerprint = hashlib.sha256(splits_bytes).hexdigest()
    splits_data = json.loads(splits_bytes.decode("utf-8"))

    assignments: List[Dict[str, Any]] = splits_data["assignments"]
    id_to_label: Dict[str, str] = splits_data["id_to_label"]
    label_to_id: Dict[str, int] = splits_data["label_to_id"]
    num_classes = len(label_to_id)

    train_rows = [r for r in assignments if r["split"] == "train"]
    val_rows = [r for r in assignments if r["split"] == "val"]
    test_rows = [r for r in assignments if r["split"] == "test"]
    trainval_rows = [r for r in assignments if r["split"] in ("train", "val")]
    cv_folds: Dict[str, List[str]] = splits_data["cv_folds"]

    if smoke:
        # 1-epoch smoke test on small batch across all 3 architectures
        smoke_results = {}
        for arch in ARCHITECTURES:
            res = train_single_run(
                arch=arch,
                train_rows=train_rows[:16],
                val_rows=val_rows[:8],
                features_dir=features_dir,
                num_classes=num_classes,
                id_to_label=id_to_label,
                device=device,
                seed=seed,
                epochs=1,
                batch_size=4,
            )
            smoke_results[arch] = {
                "param_count": res["param_count"],
                "peak_vram_mb": res["peak_vram_mb"],
                "val_accuracy": res["val_metrics"]["accuracy"],
                "val_macro_f1": res["val_metrics"]["macro_f1"],
                "train_duration_sec": res["train_duration_sec"],
            }
        return {
            "mode": "smoke",
            "device": str(device),
            "cuda_device_name": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
            "results": smoke_results,
        }

    # 1. 5-fold grouped CV on trainval_rows (50 clips) for all 3 architectures
    cv_summary: Dict[str, Any] = {}
    canonical_runs: Dict[str, Dict[str, Any]] = {}

    for arch in ARCHITECTURES:
        fold_accs: List[float] = []
        fold_f1s: List[float] = []
        fold_vrams: List[float] = []
        fold_details: List[Dict[str, Any]] = []

        for fold_name, val_clip_ids in sorted(cv_folds.items()):
            val_set = set(val_clip_ids)
            f_train = [r for r in trainval_rows if r["clip_id"] not in val_set]
            f_val = [r for r in trainval_rows if r["clip_id"] in val_set]

            run_res = train_single_run(
                arch=arch,
                train_rows=f_train,
                val_rows=f_val,
                features_dir=features_dir,
                num_classes=num_classes,
                id_to_label=id_to_label,
                device=device,
                seed=seed,
                epochs=epochs,
                batch_size=batch_size,
            )
            fold_accs.append(run_res["val_metrics"]["accuracy"])
            fold_f1s.append(run_res["val_metrics"]["macro_f1"])
            fold_vrams.append(run_res["peak_vram_mb"])
            fold_details.append(
                {
                    "fold": fold_name,
                    "best_epoch": run_res["best_epoch"],
                    "val_accuracy": run_res["val_metrics"]["accuracy"],
                    "val_macro_f1": run_res["val_metrics"]["macro_f1"],
                    "val_loss": run_res["val_loss"],
                    "peak_vram_mb": run_res["peak_vram_mb"],
                }
            )
            if fold_name == "fold_0":
                canonical_runs[arch] = run_res

        cv_summary[arch] = {
            "param_count": canonical_runs[arch]["param_count"],
            "cv_accuracy_mean": round(float(np.mean(fold_accs)), 4),
            "cv_accuracy_std": round(float(np.std(fold_accs)), 4),
            "cv_macro_f1_mean": round(float(np.mean(fold_f1s)), 4),
            "cv_macro_f1_std": round(float(np.std(fold_f1s)), 4),
            "peak_vram_mb_max": round(float(np.max(fold_vrams)), 3),
            "latency_ms_per_clip": canonical_runs[arch]["latency_ms_per_clip"],
            "folds": fold_details,
        }

    # 2. Select deployment candidate from validation CV evidence & cost
    # Rank by (cv_macro_f1_mean desc, cv_accuracy_mean desc, param_count asc)
    ranked = sorted(
        ARCHITECTURES,
        key=lambda a: (
            -cv_summary[a]["cv_macro_f1_mean"],
            -cv_summary[a]["cv_accuracy_mean"],
            cv_summary[a]["param_count"],
        ),
    )
    selected_arch = ranked[0]

    # 3. Evaluate all locked candidates ONCE on the untouched held-out test set (20 clips)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)
    test_evaluations: Dict[str, Any] = {}
    for arch in ARCHITECTURES:
        run_res = canonical_runs[arch]
        test_ds = LandmarkSequenceDataset(
            test_rows,
            features_dir=features_dir,
            norm_stats=run_res["norm_stats"],
            augment=False,
            seed=seed,
        )
        test_loader = DataLoader(
            test_ds,
            batch_size=batch_size,
            shuffle=False,
            collate_fn=collate_padded_sequences,
        )
        test_loss, test_metrics = _evaluate_loader(
            run_res["model"],
            test_loader,
            criterion,
            device,
            num_classes,
            id_to_label,
        )
        test_latency = _measure_latency_ms(run_res["model"], test_loader, device)
        test_evaluations[arch] = {
            "test_loss": round(test_loss, 4),
            "test_latency_ms_per_clip": test_latency,
            **test_metrics,
        }

    # 4. Save versioned deployment artifact in ignored artifacts/
    model_dir = artifacts_dir / "models" / "isl_pilot_v1"
    metrics_dir = artifacts_dir / "metrics" / "isl_pilot_v1"
    model_dir.mkdir(parents=True, exist_ok=True)
    metrics_dir.mkdir(parents=True, exist_ok=True)

    chosen_run = canonical_runs[selected_arch]
    model_cfg = get_model_config(selected_arch, FEATURE_DIM, num_classes, dropout=0.35)
    torch.save(
        {
            "state_dict": chosen_run["model"].state_dict(),
            "model_config": model_cfg,
            "extractor_version": "holistic_v1_374d",
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
        },
        model_dir / "model.pt",
    )

    (model_dir / "label_map.json").write_text(
        json.dumps({"label_to_id": label_to_id, "id_to_label": id_to_label}, indent=2),
        encoding="utf-8",
    )
    save_normalizer_stats(chosen_run["norm_stats"], model_dir / "normalization_stats.json")

    rejection_policy = {
        "schema_version": "1.0.0",
        "rejection_validated": False,
        "validation_status": "unvalidated",
        "reason": (
            "No independently collected unknown phrases, unrelated movement, or no-sign "
            "negative examples were available in the ISL-CSLRT pilot corpus."
        ),
        "raw_softmax_disclaimer": (
            "Raw softmax probabilities are NOT calibrated probabilities of correctness "
            "and must not be presented as calibrated confidence."
        ),
        "placeholder_heuristics": {
            "min_valid_frames": 8,
            "min_hand_detected_frames": 1,
        },
    }
    (model_dir / "rejection_policy.json").write_text(
        json.dumps(rejection_policy, indent=2),
        encoding="utf-8",
    )

    train_cmd = (
        r".\ml\.venv\Scripts\python.exe -m ml.training.train "
        f"--seed {seed} --epochs {epochs} --batch-size {batch_size}"
    )

    report = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "task": "closed_set_trimmed_video_sentence_classification",
        "device": str(device),
        "cuda_device_name": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
        "seed": seed,
        "split_strategy": splits_data["split_strategy"],
        "signer_overlap_possible": splits_data["signer_overlap_possible"],
        "dataset_fingerprint_sha256": dataset_fingerprint,
        "sample_counts": {
            "train": len(train_rows),
            "val": len(val_rows),
            "test": len(test_rows),
            "total_pilot": len(assignments),
            "num_classes": num_classes,
        },
        "selected_deployment_candidate": selected_arch,
        "selection_rationale": (
            "Selected solely from 5-fold grouped validation macro-F1, accuracy, and parameter cost; "
            "held-out test set was evaluated only once after candidate selection."
        ),
        "cv_results": cv_summary,
        "held_out_test_results": test_evaluations,
        "rejection_policy": rejection_policy,
        "reproducible_command": train_cmd,
        "limitations": [
            "Small pilot dataset (70 recordings total: 40 train, 10 val, 20 test across 10 classes) limits statistical power.",
            "Splits are recording-disjoint (known_signer is null), so signer overlap across splits is possible.",
            "Out-of-vocabulary / unknown-phrase / no-sign rejection is unvalidated due to lack of negative samples.",
            "Closed-set sentence classification only; does not perform continuous or open-ended ISL translation.",
        ],
    }

    (model_dir / "model_metadata.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )
    (metrics_dir / "evaluation_report.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )
    return report


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Train and compare Phase 4D ISL phrase recognition models.")
    parser.add_argument("--splits", default=str(repo_root / "data" / "splits" / "isl_cslrt_pilot_v1" / "splits.json"))
    parser.add_argument("--features-dir", default=str(repo_root / "data" / "processed" / "isl_cslrt_features_v1"))
    parser.add_argument("--artifacts-dir", default=str(repo_root / "artifacts"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--smoke", action="store_true", help="Run a 1-epoch small-batch smoke test.")
    args = parser.parse_args(argv)

    result = run_pilot_experiment(
        splits_path=Path(args.splits),
        features_dir=Path(args.features_dir),
        artifacts_dir=Path(args.artifacts_dir),
        seed=args.seed,
        smoke=args.smoke,
        epochs=args.epochs,
        batch_size=args.batch_size,
    )
    print(json.dumps(result, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
