import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from ml.features.landmarks import (
    DEFAULT_HOLISTIC_MODEL_PATH,
    EXTRACTOR_VERSION,
    extract_video_features,
)
from ml.features.preprocessing import FEATURE_DIM, fit_normalizer, save_normalizer_stats


def run_batch_extraction(
    splits_path: Path,
    dataset_root: Path,
    output_dir: Path,
    model_path: Optional[Path] = None,
    limit: Optional[int] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Extract and cache versioned landmark features for all recordings in splits.json.
    Supports resume after interruption (skips cached .npz with matching sha256 + extractor_version),
    flags failed detections, and fits normalization ONLY on the training split.
    """
    splits_data = json.loads(splits_path.read_text(encoding="utf-8"))
    assignments: List[Dict[str, Any]] = splits_data.get("assignments", [])
    if limit is not None:
        assignments = assignments[:limit]

    clips_dir = output_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    resolved_model = Path(model_path) if model_path else DEFAULT_HOLISTIC_MODEL_PATH

    manifest_items: List[Dict[str, Any]] = []
    failed_clips: List[Dict[str, Any]] = []
    train_sequences: List[np.ndarray] = []
    resumed_count = 0
    extracted_count = 0

    for row in assignments:
        clip_id = row["clip_id"]
        sha256 = row["sha256"]
        rel_path = row["source_relative_path"]
        video_path = (dataset_root / rel_path).resolve()
        cache_path = clips_dir / f"{clip_id}.npz"

        use_cached = False
        if cache_path.is_file() and not force:
            try:
                with np.load(cache_path, allow_pickle=False) as cached:
                    c_sha = str(cached["sha256"].item())
                    c_ver = str(cached["extractor_version"].item())
                    if c_sha == sha256 and c_ver == EXTRACTOR_VERSION:
                        features = cached["features"]
                        stats = json.loads(str(cached["stats_json"].item()))
                        use_cached = True
                        resumed_count += 1
            except Exception:
                use_cached = False

        if not use_cached:
            try:
                result = extract_video_features(
                    video_path=video_path,
                    model_path=resolved_model,
                )
                features = result["features"]
                timestamps_ms = result["timestamps_ms"]
                stats = result["stats"]
                np.savez_compressed(
                    cache_path,
                    features=features,
                    timestamps_ms=timestamps_ms,
                    sha256=np.array(sha256),
                    extractor_version=np.array(EXTRACTOR_VERSION),
                    stats_json=np.array(json.dumps(stats)),
                )
                extracted_count += 1
            except Exception as exc:
                failed_clips.append(
                    {
                        "clip_id": clip_id,
                        "source_relative_path": rel_path,
                        "split": row["split"],
                        "error": str(exc),
                    }
                )
                continue

        if stats.get("failed_detection"):
            failed_clips.append(
                {
                    "clip_id": clip_id,
                    "source_relative_path": rel_path,
                    "split": row["split"],
                    "error": "zero_landmarks_detected",
                }
            )

        if row["split"] == "train":
            train_sequences.append(features)

        manifest_items.append(
            {
                "clip_id": clip_id,
                "phrase_id": row["phrase_id"],
                "raw_label": row["raw_label"],
                "label_id": row["label_id"],
                "split": row["split"],
                "cv_fold": row.get("cv_fold"),
                "group_id": row["group_id"],
                "sha256": sha256,
                "cache_file": f"clips/{clip_id}.npz",
                **stats,
            }
        )

    norm_stats_path = output_dir / "normalization_stats.json"
    norm_fitted = False
    if limit is None and train_sequences:
        norm_stats = fit_normalizer(train_sequences)
        save_normalizer_stats(norm_stats, norm_stats_path)
        norm_fitted = True

    total_frames = sum(item["frames_total"] for item in manifest_items)
    total_missing_hands = sum(item["both_hands_missing_frames"] for item in manifest_items)
    total_pose = sum(item["pose_detected_frames"] for item in manifest_items)
    total_lh = sum(item["left_hand_detected_frames"] for item in manifest_items)
    total_rh = sum(item["right_hand_detected_frames"] for item in manifest_items)
    total_face = sum(item["face_detected_frames"] for item in manifest_items)

    manifest = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "extractor_version": EXTRACTOR_VERSION,
        "feature_dim": FEATURE_DIM,
        "model_bundle": str(resolved_model.name),
        "splits_source": str(splits_path),
        "seed": splits_data.get("seed"),
        "is_smoke_run": limit is not None,
        "clips_processed": len(manifest_items),
        "clips_extracted_fresh": extracted_count,
        "clips_resumed_from_cache": resumed_count,
        "failed_clips_count": len(failed_clips),
        "failed_clips": failed_clips,
        "normalization_fitted_on_train_only": norm_fitted,
        "detection_summary": {
            "total_frames": total_frames,
            "pose_detected_frames": total_pose,
            "left_hand_detected_frames": total_lh,
            "right_hand_detected_frames": total_rh,
            "face_detected_frames": total_face,
            "both_hands_missing_frames": total_missing_hands,
        },
        "items": manifest_items,
    }

    (output_dir / "extraction_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    default_splits = repo_root / "data" / "splits" / "isl_cslrt_pilot_v1" / "splits.json"
    default_out = repo_root / "data" / "processed" / "isl_cslrt_features_v1"

    parser = argparse.ArgumentParser(description="Extract MediaPipe holistic landmarks for pilot splits.")
    parser.add_argument("--splits", default=str(default_splits))
    parser.add_argument("--dataset-root", default=os.environ.get("SIGNADAPT_DATASET_ROOT", ""))
    parser.add_argument("--output-dir", default=str(default_out))
    parser.add_argument("--model-path", default=str(DEFAULT_HOLISTIC_MODEL_PATH))
    parser.add_argument("--limit", type=int, default=None, help="Optional limit for smoke extraction.")
    parser.add_argument("--force", action="store_true", help="Re-extract even if cached.")
    args = parser.parse_args(argv)

    if not args.dataset_root:
        raise ValueError("SIGNADAPT_DATASET_ROOT is not set and --dataset-root was not provided.")

    manifest = run_batch_extraction(
        splits_path=Path(args.splits),
        dataset_root=Path(args.dataset_root).resolve(),
        output_dir=Path(args.output_dir),
        model_path=Path(args.model_path),
        limit=args.limit,
        force=args.force,
    )
    print(
        json.dumps(
            {
                "extractor_version": manifest["extractor_version"],
                "feature_dim": manifest["feature_dim"],
                "is_smoke_run": manifest["is_smoke_run"],
                "clips_processed": manifest["clips_processed"],
                "clips_extracted_fresh": manifest["clips_extracted_fresh"],
                "clips_resumed_from_cache": manifest["clips_resumed_from_cache"],
                "failed_clips_count": manifest["failed_clips_count"],
                "normalization_fitted_on_train_only": manifest["normalization_fitted_on_train_only"],
                "detection_summary": manifest["detection_summary"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
