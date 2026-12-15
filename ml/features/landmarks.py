from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import mediapipe as mp
import numpy as np

from ml.features.preprocessing import (
    FACE_LANDMARK_INDICES,
    FEATURE_DIM,
    FEATURE_SCHEMA_VERSION,
    NUM_FACE,
    NUM_HAND,
    NUM_POSE,
    UPPER_BODY_POSE_INDICES,
    apply_normalizer,
    frame_landmarks_to_feature_vector,
    load_normalizer_stats,
)


EXTRACTOR_VERSION = "holistic_v1_374d"
DEFAULT_HOLISTIC_MODEL_PATH = (
    Path(__file__).resolve().parents[2]
    / "artifacts"
    / "models"
    / "mediapipe"
    / "holistic_landmarker.task"
)


def _extract_subset(landmarks: Optional[List[Any]], indices: tuple[int, ...]) -> Optional[np.ndarray]:
    if not landmarks:
        return None
    max_idx = max(indices)
    if len(landmarks) <= max_idx:
        return None
    return np.array(
        [[landmarks[i].x, landmarks[i].y, landmarks[i].z] for i in indices],
        dtype=np.float32,
    )


def _extract_pose_visibility(landmarks: Optional[List[Any]], indices: tuple[int, ...]) -> Optional[np.ndarray]:
    if not landmarks or len(landmarks) <= max(indices):
        return None
    return np.array(
        [float(getattr(landmarks[i], "visibility", 1.0) or 0.0) for i in indices],
        dtype=np.float32,
    )


def _extract_hand(landmarks: Optional[List[Any]]) -> Optional[np.ndarray]:
    if not landmarks or len(landmarks) < NUM_HAND:
        return None
    return np.array(
        [[lm.x, lm.y, lm.z] for lm in landmarks[:NUM_HAND]],
        dtype=np.float32,
    )


def extract_video_features(
    video_path: Path,
    model_path: Optional[Path] = None,
    norm_stats: Optional[Dict[str, Any]] = None,
    max_frames: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Shared deterministic landmark extraction & feature preprocessing for a single video.
    Used identically by offline batch caching and single-video inference.
    """
    resolved_model = Path(model_path) if model_path else DEFAULT_HOLISTIC_MODEL_PATH
    if not resolved_model.is_file():
        raise FileNotFoundError(
            f"MediaPipe HolisticLandmarker model bundle not found at: {resolved_model}"
        )

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"Failed to open video file: {video_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    if fps <= 0:
        fps = 25.0

    BaseOptions = mp.tasks.BaseOptions
    HolisticLandmarker = mp.tasks.vision.HolisticLandmarker
    HolisticLandmarkerOptions = mp.tasks.vision.HolisticLandmarkerOptions
    VisionRunningMode = mp.tasks.vision.RunningMode

    options = HolisticLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(resolved_model)),
        running_mode=VisionRunningMode.VIDEO,
    )

    feature_rows: List[np.ndarray] = []
    timestamps_ms: List[int] = []
    pose_detected = 0
    lh_detected = 0
    rh_detected = 0
    face_detected = 0
    both_hands_missing = 0

    frame_idx = 0
    last_ts = -1

    try:
        with HolisticLandmarker.create_from_options(options) as landmarker:
            while True:
                if max_frames is not None and frame_idx >= max_frames:
                    break
                ok, frame_bgr = cap.read()
                if not ok or frame_bgr is None:
                    break

                ts_ms = int(round((frame_idx / fps) * 1000.0))
                if ts_ms <= last_ts:
                    ts_ms = last_ts + 1
                last_ts = ts_ms

                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
                result = landmarker.detect_for_video(mp_image, ts_ms)

                pose_xyz = _extract_subset(result.pose_landmarks, UPPER_BODY_POSE_INDICES)
                pose_vis = _extract_pose_visibility(result.pose_landmarks, UPPER_BODY_POSE_INDICES)
                lh_xyz = _extract_hand(result.left_hand_landmarks)
                rh_xyz = _extract_hand(result.right_hand_landmarks)
                face_xyz = _extract_subset(result.face_landmarks, FACE_LANDMARK_INDICES)

                if pose_xyz is not None:
                    pose_detected += 1
                if lh_xyz is not None:
                    lh_detected += 1
                if rh_xyz is not None:
                    rh_detected += 1
                if face_xyz is not None:
                    face_detected += 1
                if lh_xyz is None and rh_xyz is None:
                    both_hands_missing += 1

                vec = frame_landmarks_to_feature_vector(
                    pose_xyz=pose_xyz,
                    pose_vis=pose_vis,
                    left_hand_xyz=lh_xyz,
                    right_hand_xyz=rh_xyz,
                    face_xyz=face_xyz,
                    left_handedness=1.0 if lh_xyz is not None else 0.0,
                    right_handedness=1.0 if rh_xyz is not None else 0.0,
                )
                feature_rows.append(vec)
                timestamps_ms.append(ts_ms)
                frame_idx += 1
    finally:
        cap.release()

    if not feature_rows:
        raise RuntimeError(f"Video produced 0 readable frames: {video_path}")

    features = np.stack(feature_rows, axis=0).astype(np.float32)
    if norm_stats is not None:
        features = apply_normalizer(features, norm_stats)

    failed_detection = (lh_detected == 0 and rh_detected == 0 and pose_detected == 0)

    return {
        "extractor_version": EXTRACTOR_VERSION,
        "schema_version": FEATURE_SCHEMA_VERSION,
        "feature_dim": FEATURE_DIM,
        "features": features,
        "timestamps_ms": np.asarray(timestamps_ms, dtype=np.int64),
        "stats": {
            "frames_total": len(feature_rows),
            "fps": round(fps, 3),
            "pose_detected_frames": pose_detected,
            "left_hand_detected_frames": lh_detected,
            "right_hand_detected_frames": rh_detected,
            "face_detected_frames": face_detected,
            "both_hands_missing_frames": both_hands_missing,
            "failed_detection": failed_detection,
        },
    }


def extract_video_features_for_inference(
    video_path: Path,
    norm_stats_path: Optional[Path] = None,
    model_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Inference entry point using the exact same preprocessing and optional training normalization stats."""
    stats = load_normalizer_stats(norm_stats_path) if norm_stats_path else None
    return extract_video_features(
        video_path=video_path,
        model_path=model_path,
        norm_stats=stats,
    )
