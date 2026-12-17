import argparse
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ml.data_preparation.splits import _make_assignment_row, _write_splits_csv, verify_no_leakage


FULL_SPLIT_SCHEMA_VERSION = "1.0.0"


def build_full_splits(
    corpus_index_path: Path,
    output_dir: Path,
    min_clips_per_class: int = 5,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Build deterministic, recording-disjoint splits across all eligible ISL-CSLRT classes
    having >= min_clips_per_class uncontested decodable recordings, plus a CTC gloss vocabulary.
    """
    index_data = json.loads(corpus_index_path.read_text(encoding="utf-8"))
    clips: List[Dict[str, Any]] = index_data.get("clips", [])

    by_label: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    exclusions: List[Dict[str, Any]] = []

    for c in clips:
        if c.get("review_status") != "included" or c.get("decodable") is not True or not c.get("gloss"):
            exclusions.append(
                {
                    "clip_id": c.get("clip_id"),
                    "raw_label": c.get("raw_label"),
                    "reason": c.get("exclusion_reason") or "not_included_or_missing_gloss",
                }
            )
            continue
        lbl = c["raw_label"].strip().lower()
        by_label[lbl].append(c)

    kept_labels = sorted(lbl for lbl, rows in by_label.items() if len(rows) >= min_clips_per_class)
    dropped_labels = sorted(lbl for lbl, rows in by_label.items() if len(rows) < min_clips_per_class)
    for lbl in dropped_labels:
        for c in by_label[lbl]:
            exclusions.append(
                {
                    "clip_id": c["clip_id"],
                    "raw_label": c["raw_label"],
                    "reason": f"class_below_min_clips_{min_clips_per_class}",
                }
            )

    label_to_id = {lbl: idx for idx, lbl in enumerate(kept_labels)}
    id_to_label = {str(idx): lbl for lbl, idx in label_to_id.items()}

    assignments: List[Dict[str, Any]] = []
    cv_folds: Dict[str, List[str]] = {f"fold_{i}": [] for i in range(5)}

    for lbl in kept_labels:
        by_grp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for c in by_label[lbl]:
            by_grp[str(c["group_id"])].append(c)
        grp_list = sorted(by_grp.items(), key=lambda kv: kv[0])
        rng = random.Random(f"{seed}:{lbl}")
        rng.shuffle(grp_list)

        test_count = 2 if len(grp_list) >= 7 else 1
        val_count = 1
        test_groups = grp_list[:test_count]
        val_groups = grp_list[test_count : test_count + val_count]
        train_groups = grp_list[test_count + val_count :]

        for _gk, gclips in test_groups:
            for c in gclips:
                assignments.append(_make_assignment_row(c, label_to_id[lbl], split="test", cv_fold=None))

        for _gk, gclips in val_groups:
            for c in gclips:
                assignments.append(_make_assignment_row(c, label_to_id[lbl], split="val", cv_fold="fold_0"))
                cv_folds["fold_0"].append(c["clip_id"])

        for idx, (_gk, gclips) in enumerate(train_groups):
            fold_name = f"fold_{(idx % 4) + 1}"
            for c in gclips:
                assignments.append(_make_assignment_row(c, label_to_id[lbl], split="train", cv_fold=fold_name))
                cv_folds[fold_name].append(c["clip_id"])

    assignments.sort(key=lambda r: (r["split"], r["raw_label"], r["clip_id"]))
    verify_no_leakage(assignments, cv_folds)

    # Build CTC gloss token vocabulary (0=<blank>, 1=<unk>)
    gloss_tokens = sorted(
        {
            tok
            for r in assignments
            for tok in (r.get("gloss") or "").strip().split()
            if tok
        }
    )
    gloss_to_id = {"<blank>": 0, "<unk>": 1}
    for tok in gloss_tokens:
        gloss_to_id[tok] = len(gloss_to_id)
    id_to_gloss = {str(v): k for k, v in gloss_to_id.items()}

    split_counts = Counter(r["split"] for r in assignments)
    payload = {
        "schema_version": FULL_SPLIT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "min_clips_per_class": min_clips_per_class,
        "split_strategy": "recording-disjoint",
        "signer_overlap_possible": True,
        "num_classes": len(kept_labels),
        "dropped_classes": dropped_labels,
        "total_eligible_recordings": len(assignments),
        "total_exclusions": len(exclusions),
        "split_counts": dict(sorted(split_counts.items())),
        "label_to_id": label_to_id,
        "id_to_label": id_to_label,
        "gloss_vocab_size": len(gloss_to_id),
        "gloss_to_id": gloss_to_id,
        "id_to_gloss": id_to_gloss,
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
    (output_dir / "gloss_vocab.json").write_text(
        json.dumps({"gloss_to_id": gloss_to_id, "id_to_gloss": id_to_gloss}, indent=2),
        encoding="utf-8",
    )
    _write_splits_csv(output_dir / "splits.csv", assignments)
    return payload


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Build 98-class recording-disjoint splits & gloss vocab.")
    parser.add_argument("--index", default=str(repo_root / "data" / "processed" / "isl_cslrt_audit" / "corpus_index.json"))
    parser.add_argument("--output-dir", default=str(repo_root / "data" / "splits" / "isl_cslrt_full_v1"))
    parser.add_argument("--min-clips", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    res = build_full_splits(
        corpus_index_path=Path(args.index),
        output_dir=Path(args.output_dir),
        min_clips_per_class=args.min_clips,
        seed=args.seed,
    )
    print(
        json.dumps(
            {
                "num_classes": res["num_classes"],
                "dropped_classes": res["dropped_classes"],
                "total_eligible_recordings": res["total_eligible_recordings"],
                "split_counts": res["split_counts"],
                "gloss_vocab_size": res["gloss_vocab_size"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
