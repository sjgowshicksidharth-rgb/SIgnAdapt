import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


FEATURE_SCHEMA_VERSION = "1.0.0"

# Upper-body MediaPipe Pose indices (11 landmarks)
UPPER_BODY_POSE_INDICES: Tuple[int, ...] = (0, 2, 5, 11, 12, 13, 14, 15, 16, 23, 24)
# Relevant facial articulation indices from 468/478 FaceMesh (16 landmarks: nose, eyebrows, eyes, lips, chin)
FACE_LANDMARK_INDICES: Tuple[int, ...] = (1, 13, 14, 61, 291, 70, 63, 105, 300, 293, 334, 33, 133, 362, 263, 152)

NUM_POSE = len(UPPER_BODY_POSE_INDICES)  # 11
NUM_HAND = 21
NUM_FACE = len(FACE_LANDMARK_INDICES)  # 16

# Feature vector dimension:
# - raw pose (11*3=33) + left_hand (21*3=63) + right_hand (21*3=63) + face (16*3=48) = 207
# - wrist-relative hands (63 + 63 = 126)
# - relative hand location to shoulder midpoint (3 + 3 = 6)
# - hand orientation (9 + 9 = 18)
# - handedness scores (2)
# - missing-landmark masks (4 modality flags + 11 pose visibility flags = 15)
FEATURE_DIM = 207 + 126 + 6 + 18 + 2 + 15  # 374


def _safe_unit(vec: np.ndarray, eps: float = 1e-6) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm < eps:
        return np.zeros_like(vec, dtype=np.float32)
    return (vec / norm).astype(np.float32)


def _compute_hand_geometry(hand_xyz: np.ndarray, present: bool) -> Tuple[np.ndarray, np.ndarray]:
    """
    Compute wrist-relative finger geometry (21*3=63) and hand orientation (9:
    wrist->middle_mcp, index_mcp->pinky_mcp, palm_normal).
    """
    if not present:
        return np.zeros((NUM_HAND * 3,), dtype=np.float32), np.zeros((9,), dtype=np.float32)

    wrist = hand_xyz[0]
    rel = hand_xyz - wrist[None, :]
    palm_scale = float(np.linalg.norm(hand_xyz[9] - wrist))
    if palm_scale < 1e-4:
        palm_scale = 1.0
    wrist_rel = (rel / palm_scale).reshape(-1).astype(np.float32)

    v_forward = _safe_unit(hand_xyz[9] - wrist)
    v_across = _safe_unit(hand_xyz[17] - hand_xyz[5])
    v_normal = _safe_unit(np.cross(v_forward, v_across))
    orientation = np.concatenate([v_forward, v_across, v_normal]).astype(np.float32)
    return wrist_rel, orientation


def frame_landmarks_to_feature_vector(
    pose_xyz: Optional[np.ndarray],
    pose_vis: Optional[np.ndarray],
    left_hand_xyz: Optional[np.ndarray],
    right_hand_xyz: Optional[np.ndarray],
    face_xyz: Optional[np.ndarray],
    left_handedness: float = 0.0,
    right_handedness: float = 0.0,
) -> np.ndarray:
    """
    Convert a single frame's raw landmarks into the shared 374-dim feature vector.
    Used identically by offline batch extraction and single-video inference.
    """
    pose_present = pose_xyz is not None and pose_xyz.shape == (NUM_POSE, 3)
    lh_present = left_hand_xyz is not None and left_hand_xyz.shape == (NUM_HAND, 3)
    rh_present = right_hand_xyz is not None and right_hand_xyz.shape == (NUM_HAND, 3)
    face_present = face_xyz is not None and face_xyz.shape == (NUM_FACE, 3)

    p_arr = pose_xyz.astype(np.float32) if pose_present else np.zeros((NUM_POSE, 3), dtype=np.float32)
    p_vis = (
        pose_vis.astype(np.float32)
        if (pose_present and pose_vis is not None and pose_vis.shape == (NUM_POSE,))
        else (np.ones((NUM_POSE,), dtype=np.float32) if pose_present else np.zeros((NUM_POSE,), dtype=np.float32))
    )
    lh_arr = left_hand_xyz.astype(np.float32) if lh_present else np.zeros((NUM_HAND, 3), dtype=np.float32)
    rh_arr = right_hand_xyz.astype(np.float32) if rh_present else np.zeros((NUM_HAND, 3), dtype=np.float32)
    f_arr = face_xyz.astype(np.float32) if face_present else np.zeros((NUM_FACE, 3), dtype=np.float32)

    lh_rel_geom, lh_orient = _compute_hand_geometry(lh_arr, lh_present)
    rh_rel_geom, rh_orient = _compute_hand_geometry(rh_arr, rh_present)

    # Relative hand location wrt shoulder midpoint (pose indices 3=left_shoulder, 4=right_shoulder in UPPER_BODY_POSE_INDICES)
    if pose_present:
        l_shoulder = p_arr[3]
        r_shoulder = p_arr[4]
        shoulder_mid = 0.5 * (l_shoulder + r_shoulder)
        torso_scale = float(np.linalg.norm(l_shoulder - r_shoulder))
        if torso_scale < 1e-4:
            torso_scale = 1.0
        lh_loc = ((lh_arr[0] - shoulder_mid) / torso_scale).astype(np.float32) if lh_present else np.zeros((3,), dtype=np.float32)
        rh_loc = ((rh_arr[0] - shoulder_mid) / torso_scale).astype(np.float32) if rh_present else np.zeros((3,), dtype=np.float32)
    else:
        lh_loc = np.zeros((3,), dtype=np.float32)
        rh_loc = np.zeros((3,), dtype=np.float32)

    handedness = np.array(
        [left_handedness if lh_present else 0.0, right_handedness if rh_present else 0.0],
        dtype=np.float32,
    )
    modality_mask = np.array(
        [
            1.0 if lh_present else 0.0,
            1.0 if rh_present else 0.0,
            1.0 if pose_present else 0.0,
            1.0 if face_present else 0.0,
        ],
        dtype=np.float32,
    )

    vec = np.concatenate(
        [
            p_arr.reshape(-1),
            lh_arr.reshape(-1),
            rh_arr.reshape(-1),
            f_arr.reshape(-1),
            lh_rel_geom,
            rh_rel_geom,
            lh_loc,
            rh_loc,
            lh_orient,
            rh_orient,
            handedness,
            modality_mask,
            p_vis,
        ]
    ).astype(np.float32)

    assert vec.shape == (FEATURE_DIM,), f"Expected {FEATURE_DIM} dims, got {vec.shape}"
    return vec


def fit_normalizer(train_sequences: List[np.ndarray]) -> Dict[str, Any]:
    """
    Fit per-dimension mean/std ONLY on training sequences (continuous feature indices 0..356).
    Binary/mask and handedness tail dims (357..373) are left unscaled (mean=0, std=1).
    """
    if not train_sequences:
        raise ValueError("Cannot fit normalizer on empty training sequence list.")

    stacked = np.concatenate(train_sequences, axis=0)  # (N_frames, FEATURE_DIM)
    mean = np.zeros((FEATURE_DIM,), dtype=np.float32)
    std = np.ones((FEATURE_DIM,), dtype=np.float32)

    cont_end = FEATURE_DIM - 17  # leave 2 handedness + 15 masks unscaled
    cont_slice = stacked[:, :cont_end]
    mean[:cont_end] = np.mean(cont_slice, axis=0).astype(np.float32)
    computed_std = np.std(cont_slice, axis=0).astype(np.float32)
    std[:cont_end] = np.where(computed_std < 1e-4, 1.0, computed_std).astype(np.float32)

    return {
        "schema_version": FEATURE_SCHEMA_VERSION,
        "feature_dim": FEATURE_DIM,
        "num_train_sequences": len(train_sequences),
        "num_train_frames": int(stacked.shape[0]),
        "mean": mean.tolist(),
        "std": std.tolist(),
    }


def apply_normalizer(sequence: np.ndarray, stats: Dict[str, Any]) -> np.ndarray:
    mean = np.asarray(stats["mean"], dtype=np.float32)
    std = np.asarray(stats["std"], dtype=np.float32)
    return ((sequence.astype(np.float32) - mean[None, :]) / std[None, :]).astype(np.float32)


def save_normalizer_stats(stats: Dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stats, indent=2), encoding="utf-8")


def load_normalizer_stats(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
