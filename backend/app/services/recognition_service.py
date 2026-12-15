import hashlib
import json
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import torch

from app.core.config import Settings
from app.schemas.models import ComponentReadiness

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from ml.features.landmarks import EXTRACTOR_VERSION, extract_video_features  # noqa: E402
from ml.features.preprocessing import FEATURE_DIM, FEATURE_SCHEMA_VERSION, load_normalizer_stats  # noqa: E402
from ml.models.classifiers import build_model  # noqa: E402


class RecognitionServiceError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: Optional[Any] = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


def _phrase_id_for_label(label: str) -> str:
    digest = hashlib.sha256(label.strip().lower().encode("utf-8")).hexdigest()[:12]
    return f"phrase_{digest}"


def _compute_motion_score(raw_features: np.ndarray) -> float:
    """
    Compute mean frame-to-frame L2 displacement over wrist-relative + hand location dims
    (indices 207..339) on frames where at least one hand is detected.
    """
    if raw_features.shape[0] < 2:
        return 0.0
    # Modality mask indices: [-15:-11] -> [lh, rh, pose, face]
    lh_present = raw_features[:, -15] > 0.5
    rh_present = raw_features[:, -14] > 0.5
    any_hand = lh_present | rh_present
    if int(any_hand.sum()) < 2:
        return 0.0

    # Relative hand location (dims 333..339) + wrist-relative hand geometry (dims 207..333)
    hand_feats = raw_features[any_hand, 207:339]
    diffs = np.diff(hand_feats, axis=0)
    per_step = np.linalg.norm(diffs, axis=1)
    return round(float(np.mean(per_step)), 5) if per_step.size > 0 else 0.0


class SignRecognitionService:
    """Loads the verified Stage 4D pilot checkpoint once and runs shared Stage 4C inference."""

    def __init__(self, model_dir: Path, mediapipe_model_path: Path, settings: Settings):
        self.model_dir = model_dir
        self.mediapipe_model_path = mediapipe_model_path
        self.settings = settings
        self._loaded = False
        self._lock = threading.Lock()
        self._load_error: Optional[str] = None
        self._bundle: Optional[Dict[str, Any]] = None

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            self._load_internal()

    def _load_internal(self) -> None:

        ckpt_path = self.model_dir / "model.pt"
        label_path = self.model_dir / "label_map.json"
        norm_path = self.model_dir / "normalization_stats.json"
        policy_path = self.model_dir / "rejection_policy.json"

        missing = [
            p.name
            for p in (ckpt_path, label_path, norm_path, policy_path, self.mediapipe_model_path)
            if not p.is_file()
        ]
        if missing:
            self._load_error = f"Missing required model artifacts: {', '.join(missing)}"
            return

        try:
            # Load on CPU in FastAPI worker threads for thread safety & low single-clip latency (~2 ms).
            device = torch.device("cpu")
            ckpt = torch.load(ckpt_path, map_location=device, weights_only=True)
            if ckpt.get("extractor_version") != EXTRACTOR_VERSION:
                self._load_error = (
                    f"Extractor version mismatch: checkpoint={ckpt.get('extractor_version')} "
                    f"expected={EXTRACTOR_VERSION}"
                )
                return
            if ckpt.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
                self._load_error = (
                    f"Feature schema mismatch: checkpoint={ckpt.get('feature_schema_version')} "
                    f"expected={FEATURE_SCHEMA_VERSION}"
                )
                return

            cfg = ckpt["model_config"]
            if cfg.get("input_dim") != FEATURE_DIM:
                self._load_error = f"Input dim mismatch: {cfg.get('input_dim')} != {FEATURE_DIM}"
                return

            label_data = json.loads(label_path.read_text(encoding="utf-8"))
            id_to_label = label_data["id_to_label"]
            if len(id_to_label) != cfg["num_classes"]:
                self._load_error = "Label map size does not match model num_classes."
                return

            norm_stats = load_normalizer_stats(norm_path)
            rejection_policy = json.loads(policy_path.read_text(encoding="utf-8"))

            model = build_model(
                arch=cfg["arch"],
                input_dim=cfg["input_dim"],
                num_classes=cfg["num_classes"],
                dropout=cfg.get("dropout", 0.35),
            ).to(device)
            model.load_state_dict(ckpt["state_dict"])
            model.eval()

            self._bundle = {
                "model": model,
                "model_config": cfg,
                "model_version": f"{self.model_dir.name}:{cfg['arch']}",
                "id_to_label": id_to_label,
                "supported_vocabulary": [id_to_label[str(i)] for i in range(cfg["num_classes"])],
                "norm_stats": norm_stats,
                "rejection_policy": rejection_policy,
                "device": device,
            }
        except Exception as exc:
            self._load_error = f"Failed to load recognition model: {exc}"
            self._bundle = None

    def readiness(self) -> ComponentReadiness:
        # Verify artifact files and metadata without forcing torch.load on worker threads
        ckpt_path = self.model_dir / "model.pt"
        label_path = self.model_dir / "label_map.json"
        norm_path = self.model_dir / "normalization_stats.json"
        policy_path = self.model_dir / "rejection_policy.json"
        meta_path = self.model_dir / "model_metadata.json"

        missing = [
            p.name
            for p in (ckpt_path, label_path, norm_path, policy_path, self.mediapipe_model_path)
            if not p.is_file()
        ]
        if missing:
            return ComponentReadiness(
                status="unavailable",
                available=False,
                provider=None,
                message=f"Missing required model artifacts: {', '.join(missing)}",
            )

        if self._bundle is not None:
            vocab_size = len(self._bundle["supported_vocabulary"])
            provider = self._bundle["model_version"]
        else:
            if self._load_error:
                return ComponentReadiness(
                    status="unavailable",
                    available=False,
                    provider=None,
                    message=self._load_error,
                )
            label_data = json.loads(label_path.read_text(encoding="utf-8"))
            vocab_size = len(label_data.get("id_to_label", {}))
            arch = "transformer"
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                arch = meta.get("selected_deployment_candidate", arch)
            provider = f"{self.model_dir.name}:{arch}"

        return ComponentReadiness(
            status="ready",
            available=True,
            provider=provider,
            message=(
                f"Closed-set {vocab_size}-phrase ISL pilot recognizer ready "
                "(recording-disjoint; out-of-vocabulary rejection unvalidated)."
            ),
        )

    def recognize_video_file(self, video_path: Path) -> Dict[str, Any]:
        t_total_start = time.perf_counter()
        self._ensure_loaded()
        if self._bundle is None:
            raise RecognitionServiceError(
                503,
                "sign_model_unavailable",
                self._load_error or "ISL sign recognition model is not loaded.",
            )

        # Validate container decodability & duration before full landmark extraction
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            cap.release()
            raise RecognitionServiceError(422, "invalid_or_damaged_media", "Uploaded video could not be decoded.")

        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            ok_first, first_frame = cap.read()
            if not ok_first or first_frame is None:
                raise RecognitionServiceError(
                    422,
                    "invalid_or_damaged_media",
                    "Uploaded video has no readable frames or is damaged.",
                )
            if fps > 0 and frame_count > 0:
                est_duration = frame_count / fps
                if est_duration > self.settings.max_sign_video_duration_sec:
                    raise RecognitionServiceError(
                        422,
                        "video_too_long",
                        f"Video duration ({est_duration:.1f}s) exceeds maximum allowed "
                        f"{self.settings.max_sign_video_duration_sec:.1f}s.",
                    )
        finally:
            cap.release()

        # Run shared Stage 4C landmark extraction (unnormalized first to check motion, then normalize)
        t_pre_start = time.perf_counter()
        try:
            extracted = extract_video_features(
                video_path=video_path,
                model_path=self.mediapipe_model_path,
                norm_stats=None,
            )
        except Exception as exc:
            raise RecognitionServiceError(
                422,
                "invalid_or_damaged_media",
                f"Failed to extract landmarks from video: {exc}",
            ) from exc

        raw_features: np.ndarray = extracted["features"]
        stats: Dict[str, Any] = extracted["stats"]
        frames_total = int(stats["frames_total"])
        fps_actual = float(stats["fps"]) or 25.0
        duration_sec = round(frames_total / fps_actual, 3)

        if duration_sec > self.settings.max_sign_video_duration_sec:
            raise RecognitionServiceError(
                422,
                "video_too_long",
                f"Video duration ({duration_sec:.1f}s) exceeds maximum allowed "
                f"{self.settings.max_sign_video_duration_sec:.1f}s.",
            )

        motion_score = _compute_motion_score(raw_features)
        pre_ms = round((time.perf_counter() - t_pre_start) * 1000.0, 3)

        bundle = self._bundle
        policy = bundle["rejection_policy"]
        vocab = bundle["supported_vocabulary"]
        base_meta = {
            "supported_vocabulary": vocab,
            "model_version": bundle["model_version"],
            "extractor_version": EXTRACTOR_VERSION,
            "rejection_validated": bool(policy.get("rejection_validated", False)),
            "uncertainty_note": policy.get("raw_softmax_disclaimer"),
            "detection_stats": {
                **stats,
                "duration_sec": duration_sec,
                "motion_score": motion_score,
            },
        }

        # Check insufficient duration / frames
        if frames_total < 8 or duration_sec < self.settings.min_sign_video_duration_sec:
            end_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)
            return {
                **base_meta,
                "status": "insufficient_motion",
                "phrase_id": None,
                "english_caption": None,
                "raw_softmax_score": None,
                "top_k": [],
                "retry_recommended": True,
                "message": "Recording is too short (< 8 frames). Please record a full sign and retry.",
                "timing": {
                    "preprocessing_ms": pre_ms,
                    "model_inference_ms": 0.0,
                    "end_to_end_ms": end_ms,
                },
            }

        # Check visibility (hands & pose)
        hands_detected = int(stats["left_hand_detected_frames"]) + int(stats["right_hand_detected_frames"])
        if stats.get("failed_detection") or hands_detected < 3:
            end_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)
            return {
                **base_meta,
                "status": "low_visibility",
                "phrase_id": None,
                "english_caption": None,
                "raw_softmax_score": None,
                "top_k": [],
                "retry_recommended": True,
                "message": "Hands were not clearly visible in the video. Improve lighting, keep hands in frame, and retry.",
                "timing": {
                    "preprocessing_ms": pre_ms,
                    "model_inference_ms": 0.0,
                    "end_to_end_ms": end_ms,
                },
            }

        # Check tracked motion
        if motion_score < self.settings.sign_min_motion_score:
            end_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)
            return {
                **base_meta,
                "status": "insufficient_motion",
                "phrase_id": None,
                "english_caption": None,
                "raw_softmax_score": None,
                "top_k": [],
                "retry_recommended": True,
                "message": "Insufficient signing motion detected. Perform the sign clearly and retry.",
                "timing": {
                    "preprocessing_ms": pre_ms,
                    "model_inference_ms": 0.0,
                    "end_to_end_ms": end_ms,
                },
            }

        # Normalize using training-only stats & run model forward pass
        from ml.features.preprocessing import apply_normalizer

        t_model_start = time.perf_counter()
        normed = apply_normalizer(raw_features, bundle["norm_stats"])
        device = bundle["device"]
        x = torch.from_numpy(normed).unsqueeze(0).to(device)
        lengths = torch.tensor([normed.shape[0]], dtype=torch.long, device=device)
        mask = torch.ones((1, normed.shape[0]), dtype=torch.bool, device=device)

        with torch.no_grad():
            logits = bundle["model"](x, lengths, mask)
            if device.type == "cuda":
                torch.cuda.synchronize()
            scores = torch.softmax(logits, dim=-1).squeeze(0).cpu().numpy()

        model_ms = round((time.perf_counter() - t_model_start) * 1000.0, 3)

        top_indices = np.argsort(-scores)[:3]
        id_to_label = bundle["id_to_label"]
        top_k = [
            {
                "label_id": int(idx),
                "phrase_id": _phrase_id_for_label(id_to_label[str(int(idx))]),
                "label": id_to_label[str(int(idx))],
                "raw_softmax_score": round(float(scores[idx]), 6),
            }
            for idx in top_indices
        ]

        top1 = top_k[0]["raw_softmax_score"]
        top2 = top_k[1]["raw_softmax_score"] if len(top_k) > 1 else 0.0
        margin = top1 - top2

        is_uncertain = (top1 < self.settings.sign_uncertainty_threshold) or (margin < self.settings.sign_min_margin)
        status = "uncertain" if is_uncertain else "recognized"
        end_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)

        return {
            **base_meta,
            "status": status,
            "phrase_id": top_k[0]["phrase_id"],
            "english_caption": top_k[0]["label"],
            "raw_softmax_score": top1,
            "top_k": top_k,
            "retry_recommended": is_uncertain,
            "message": (
                "Prediction is uncertain; please retry signing clearly or verify against supported phrases."
                if is_uncertain
                else f"Model prediction from 10-phrase closed-set pilot: '{top_k[0]['label']}'."
            ),
            "timing": {
                "preprocessing_ms": pre_ms,
                "model_inference_ms": model_ms,
                "end_to_end_ms": end_ms,
            },
        }


@lru_cache(maxsize=4)
def _cached_recognition_service(
    model_dir_str: str,
    mediapipe_path_str: str,
    max_bytes: int,
    max_dur: float,
    min_dur: float,
    unc_thresh: float,
    min_margin: float,
    min_motion: float,
) -> SignRecognitionService:
    settings = Settings(
        sign_model_dir=model_dir_str,
        mediapipe_model_path=mediapipe_path_str,
        max_sign_video_bytes=max_bytes,
        max_sign_video_duration_sec=max_dur,
        min_sign_video_duration_sec=min_dur,
        sign_uncertainty_threshold=unc_thresh,
        sign_min_margin=min_margin,
        sign_min_motion_score=min_motion,
    )
    return SignRecognitionService(
        model_dir=Path(model_dir_str),
        mediapipe_model_path=Path(mediapipe_path_str),
        settings=settings,
    )


def get_recognition_service(settings: Settings) -> SignRecognitionService:
    return _cached_recognition_service(
        settings.sign_model_dir,
        settings.mediapipe_model_path,
        settings.max_sign_video_bytes,
        settings.max_sign_video_duration_sec,
        settings.min_sign_video_duration_sec,
        settings.sign_uncertainty_threshold,
        settings.sign_min_margin,
        settings.sign_min_motion_score,
    )
