import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ml.data_preparation.pilot_catalog import PILOT_PHRASES


SPLIT_SCHEMA_VERSION = "1.0.0"


class LeakageError(RuntimeError):
    """Raised when any source recording, clip_id, or duplicate group leaks across splits."""


def verify_no_leakage(assignments: List[Dict[str, Any]], cv_folds: Dict[str, List[str]]) -> None:
    """Assert zero overlap of source_relative_path, clip_id, or group_id across train/val/test."""
    by_split: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in assignments:
        by_split[row["split"]].append(row)

    split_names = ("train", "val", "test")
    for key in ("clip_id", "source_relative_path", "group_id"):
        seen: Dict[str, str] = {}
        for sp in split_names:
            for row in by_split.get(sp, []):
                val = row[key]
                if val in seen and seen[val] != sp:
                    raise LeakageError(
                        f"Leakage detected for {key}='{val}' across splits '{seen[val]}' and '{sp}'."
                    )
                seen[val] = sp

    # Verify CV folds are disjoint across trainval clips
    fold_seen: Dict[str, str] = {}
    for fold_name, clip_ids in cv_folds.items():
        for cid in clip_ids:
            if cid in fold_seen:
                raise LeakageError(
                    f"CV fold leakage detected: clip_id '{cid}' in both '{fold_seen[cid]}' and '{fold_name}'."
                )
            fold_seen[cid] = fold_name


def build_pilot_splits(
    corpus_index_path: Path,
    conflict_report_path: Path,
    output_dir: Path,
    seed: int = 42,
    target_phrases: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Build deterministic, leakage-safe splits for the Stage 4B pilot vocabulary.
    Uses signer-disjoint splitting when known_signer is reliably populated, otherwise
    recording-disjoint splitting grouped by group_id (SHA-256) with explicit overlap notice.
    """
    phrases = target_phrases or list(PILOT_PHRASES)
    phrase_set = {p.strip().lower() for p in phrases}

    index_data = json.loads(corpus_index_path.read_text(encoding="utf-8"))
    clips: List[Dict[str, Any]] = index_data.get("clips", [])
    conflict_data = (
        json.loads(conflict_report_path.read_text(encoding="utf-8"))
        if conflict_report_path.is_file()
        else {}
    )

    eligible: List[Dict[str, Any]] = []
    exclusions: List[Dict[str, Any]] = []

    for clip in clips:
        raw_lbl = clip.get("raw_label", "").strip().lower()
        if raw_lbl not in phrase_set:
            continue
        if clip.get("review_status") != "included" or clip.get("decodable") is not True:
            exclusions.append(
                {
                    "clip_id": clip.get("clip_id"),
                    "raw_label": clip.get("raw_label"),
                    "source_relative_path": clip.get("source_relative_path"),
                    "reason": clip.get("exclusion_reason") or f"review_status:{clip.get('review_status')}",
                }
            )
            continue
        eligible.append(clip)

    # Label map sorted deterministically
    sorted_labels = sorted({c["raw_label"].strip().lower() for c in eligible})
    label_to_id = {lbl: idx for idx, lbl in enumerate(sorted_labels)}
    id_to_label = {str(idx): lbl for lbl, idx in label_to_id.items()}

    # Determine signer-disjoint vs recording-disjoint
    all_signers_known = bool(eligible) and all(c.get("known_signer") is not None for c in eligible)
    split_strategy = "signer-disjoint" if all_signers_known else "recording-disjoint"
    group_field = "known_signer" if all_signers_known else "group_id"

    # Group eligible recordings by (label, group_key) so duplicates/variants stay together
    groups_by_label: Dict[str, List[Tuple[str, List[Dict[str, Any]]]]] = {}
    for lbl in sorted_labels:
        lbl_clips = [c for c in eligible if c["raw_label"].strip().lower() == lbl]
        by_grp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for c in lbl_clips:
            by_grp[str(c[group_field])].append(c)
        grp_list = sorted(by_grp.items(), key=lambda kv: kv[0])
        rng = random.Random(f"{seed}:{lbl}")
        rng.shuffle(grp_list)
        groups_by_label[lbl] = grp_list

    # For each class (7 recording groups in pilot):
    # - 2 groups -> held-out test set (never used for model/threshold selection)
    # - remaining 5 groups -> 5-fold grouped CV (fold_0 = val, fold_1..4 = train)
    assignments: List[Dict[str, Any]] = []
    cv_folds: Dict[str, List[str]] = {f"fold_{i}": [] for i in range(5)}

    for lbl in sorted_labels:
        grp_list = groups_by_label[lbl]
        if len(grp_list) < 3:
            raise ValueError(f"Class '{lbl}' has fewer than 3 independent recording groups ({len(grp_list)}).")

        test_count = 2 if len(grp_list) >= 6 else 1
        test_groups = grp_list[:test_count]
        trainval_groups = grp_list[test_count:]

        for _grp_key, grp_clips in test_groups:
            for c in grp_clips:
                assignments.append(
                    _make_assignment_row(c, label_to_id[lbl], split="test", cv_fold=None)
                )

        for idx, (_grp_key, grp_clips) in enumerate(trainval_groups):
            fold_idx = idx % 5
            fold_name = f"fold_{fold_idx}"
            split_name = "val" if fold_idx == 0 else "train"
            for c in grp_clips:
                assignments.append(
                    _make_assignment_row(c, label_to_id[lbl], split=split_name, cv_fold=fold_name)
                )
                cv_folds[fold_name].append(c["clip_id"])

    assignments.sort(key=lambda r: (r["split"], r["raw_label"], r["clip_id"]))
    verify_no_leakage(assignments, cv_folds)

    split_counts = Counter(r["split"] for r in assignments)
    class_split_counts: Dict[str, Dict[str, int]] = {}
    for lbl in sorted_labels:
        lbl_rows = [r for r in assignments if r["raw_label"].strip().lower() == lbl]
        c_counts = Counter(r["split"] for r in lbl_rows)
        class_split_counts[lbl] = {
            "total": len(lbl_rows),
            "train": c_counts["train"],
            "val": c_counts["val"],
            "test": c_counts["test"],
        }

    payload = {
        "schema_version": SPLIT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "split_strategy": split_strategy,
        "signer_overlap_possible": not all_signers_known,
        "signer_overlap_note": (
            "known_signer is null in Stage 4A audit; splits are recording-disjoint by group_id (SHA-256) "
            "and may share signers across splits. Do not claim signer-independent generalization."
            if not all_signers_known
            else "Splits are signer-disjoint."
        ),
        "source_index": str(corpus_index_path),
        "cross_label_conflicts_excluded_in_stage4a": len(conflict_data.get("cross_label_sha256_conflicts", [])),
        "total_eligible_recordings": len(assignments),
        "total_exclusions": len(exclusions),
        "split_counts": dict(sorted(split_counts.items())),
        "class_split_counts": class_split_counts,
        "label_to_id": label_to_id,
        "id_to_label": id_to_label,
        "cv_folds": cv_folds,
        "assignments": assignments,
        "exclusions": exclusions,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "splits.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_dir / "label_map.json").write_text(
        json.dumps({"label_to_id": label_to_id, "id_to_label": id_to_label}, indent=2),
        encoding="utf-8",
    )
    _write_splits_csv(output_dir / "splits.csv", assignments)
    return payload


def _make_assignment_row(clip: Dict[str, Any], label_id: int, split: str, cv_fold: Optional[str]) -> Dict[str, Any]:
    return {
        "clip_id": clip["clip_id"],
        "phrase_id": clip["phrase_id"],
        "raw_label": clip["raw_label"],
        "label_id": label_id,
        "gloss": clip.get("gloss"),
        "source_relative_path": clip["source_relative_path"],
        "sha256": clip["sha256"],
        "group_id": clip["group_id"],
        "known_signer": clip.get("known_signer"),
        "split": split,
        "cv_fold": cv_fold,
    }


def _write_splits_csv(path: Path, assignments: List[Dict[str, Any]]) -> None:
    fieldnames = [
        "clip_id",
        "phrase_id",
        "raw_label",
        "label_id",
        "gloss",
        "source_relative_path",
        "sha256",
        "group_id",
        "known_signer",
        "split",
        "cv_fold",
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in assignments:
            writer.writerow(row)


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    default_index = repo_root / "data" / "processed" / "isl_cslrt_audit" / "corpus_index.json"
    default_conflict = repo_root / "data" / "processed" / "isl_cslrt_audit" / "conflict_report.json"
    default_out = repo_root / "data" / "splits" / "isl_cslrt_pilot_v1"

    parser = argparse.ArgumentParser(description="Build leakage-safe recording-disjoint pilot splits.")
    parser.add_argument("--index", default=str(default_index))
    parser.add_argument("--conflicts", default=str(default_conflict))
    parser.add_argument("--output-dir", default=str(default_out))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    result = build_pilot_splits(
        corpus_index_path=Path(args.index),
        conflict_report_path=Path(args.conflicts),
        output_dir=Path(args.output_dir),
        seed=args.seed,
    )
    print(
        json.dumps(
            {
                "split_strategy": result["split_strategy"],
                "signer_overlap_possible": result["signer_overlap_possible"],
                "total_eligible_recordings": result["total_eligible_recordings"],
                "split_counts": result["split_counts"],
                "class_split_counts": result["class_split_counts"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
