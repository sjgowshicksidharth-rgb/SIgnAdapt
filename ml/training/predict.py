import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import torch

from ml.features.landmarks import extract_video_features_for_inference
from ml.features.preprocessing import FEATURE_DIM, apply_normalizer, load_normalizer_stats
from ml.models.classifiers import build_model


class InvalidInputError(ValueError):
    """Raised when inference input is empty, wrong-shaped, or undecodable."""


def load_inference_bundle(model_dir: Path, device: Optional[torch.device] = None) -> Dict[str, Any]:
    resolved_device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt_path = model_dir / "model.pt"
    label_path = model_dir / "label_map.json"
    norm_path = model_dir / "normalization_stats.json"
    policy_path = model_dir / "rejection_policy.json"

    if not ckpt_path.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {ckpt_path}")

    checkpoint = torch.load(ckpt_path, map_location=resolved_device, weights_only=True)
    cfg = checkpoint["model_config"]
    model = build_model(
        arch=cfg["arch"],
        input_dim=cfg["input_dim"],
        num_classes=cfg["num_classes"],
        dropout=cfg.get("dropout", 0.35),
    ).to(resolved_device)
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()

    label_data = json.loads(label_path.read_text(encoding="utf-8"))
    norm_stats = load_normalizer_stats(norm_path)
    rejection_policy = json.loads(policy_path.read_text(encoding="utf-8"))

    return {
        "model": model,
        "model_config": cfg,
        "id_to_label": label_data["id_to_label"],
        "norm_stats": norm_stats,
        "norm_stats_path": norm_path,
        "rejection_policy": rejection_policy,
        "device": resolved_device,
    }


def predict_from_features(
    features: np.ndarray,
    bundle: Dict[str, Any],
    already_normalized: bool = False,
    top_k: int = 3,
) -> Dict[str, Any]:
    if features is None or not isinstance(features, np.ndarray):
        raise InvalidInputError("Features must be a valid numpy array.")
    if features.ndim != 2 or features.shape[0] == 0:
        raise InvalidInputError("Input sequence is empty (0 frames).")
    if features.shape[1] != FEATURE_DIM:
        raise InvalidInputError(f"Expected feature_dim={FEATURE_DIM}, got {features.shape[1]}.")
    if not np.all(np.isfinite(features)):
        raise InvalidInputError("Input features contain NaN or Inf values.")

    arr = features.astype(np.float32)
    if not already_normalized:
        arr = apply_normalizer(arr, bundle["norm_stats"])

    device = bundle["device"]
    x = torch.from_numpy(arr).unsqueeze(0).to(device)  # (1, T, D)
    lengths = torch.tensor([arr.shape[0]], dtype=torch.long, device=device)
    mask = torch.ones((1, arr.shape[0]), dtype=torch.bool, device=device)

    with torch.no_grad():
        logits = bundle["model"](x, lengths, mask)
        scores = torch.softmax(logits, dim=-1).squeeze(0).cpu().numpy()

    k = min(top_k, len(scores))
    top_indices = np.argsort(-scores)[:k]
    id_to_label = bundle["id_to_label"]

    top_predictions = [
        {
            "label_id": int(idx),
            "label": id_to_label[str(int(idx))],
            "raw_softmax_score": round(float(scores[idx]), 6),
        }
        for idx in top_indices
    ]

    policy = bundle["rejection_policy"]
    return {
        "architecture": bundle["model_config"]["arch"],
        "device": str(device),
        "frames_count": int(arr.shape[0]),
        "predicted_label_id": top_predictions[0]["label_id"],
        "predicted_label": top_predictions[0]["label"],
        "top_k": top_predictions,
        "rejection_validated": bool(policy.get("rejection_validated", False)),
        "note": policy.get("raw_softmax_disclaimer"),
    }


def predict_from_npz(npz_path: Path, bundle: Dict[str, Any]) -> Dict[str, Any]:
    if not npz_path.is_file():
        raise InvalidInputError(f"Feature file not found: {npz_path}")
    with np.load(npz_path, allow_pickle=False) as data:
        if "features" not in data:
            raise InvalidInputError("NPZ file does not contain 'features' key.")
        feats = data["features"]
    return predict_from_features(feats, bundle, already_normalized=False)


def predict_from_video(video_path: Path, bundle: Dict[str, Any]) -> Dict[str, Any]:
    if not video_path.is_file():
        raise InvalidInputError(f"Video file not found: {video_path}")
    extracted = extract_video_features_for_inference(
        video_path=video_path,
        norm_stats_path=bundle["norm_stats_path"],
    )
    if extracted["stats"].get("failed_detection"):
        raise InvalidInputError("No pose or hand landmarks detected in the video.")
    return predict_from_features(extracted["features"], bundle, already_normalized=True)


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    default_model_dir = repo_root / "artifacts" / "models" / "isl_pilot_v1"

    parser = argparse.ArgumentParser(description="Fresh-process inference for SignAdapt Phase 4D pilot.")
    parser.add_argument("--model-dir", default=str(default_model_dir))
    parser.add_argument("--video", default=None, help="Path to trimmed MP4 video.")
    parser.add_argument("--features", default=None, help="Path to cached .npz feature file.")
    args = parser.parse_args(argv)

    bundle = load_inference_bundle(Path(args.model_dir))
    if args.video:
        result = predict_from_video(Path(args.video), bundle)
    elif args.features:
        result = predict_from_npz(Path(args.features), bundle)
    else:
        raise InvalidInputError("Provide either --video or --features.")

    print(json.dumps(result, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
