import numpy as np

from ml.features.preprocessing import (
    FEATURE_DIM,
    NUM_FACE,
    NUM_HAND,
    NUM_POSE,
    apply_normalizer,
    fit_normalizer,
    frame_landmarks_to_feature_vector,
)


def test_frame_feature_vector_dimensions_and_masks():
    pose = np.ones((NUM_POSE, 3), dtype=np.float32) * 0.5
    pose[3] = [0.3, 0.5, 0.0]  # left shoulder
    pose[4] = [0.7, 0.5, 0.0]  # right shoulder
    vis = np.ones((NUM_POSE,), dtype=np.float32)

    lh = np.random.RandomState(0).rand(NUM_HAND, 3).astype(np.float32)
    face = np.ones((NUM_FACE, 3), dtype=np.float32) * 0.2

    # Right hand missing
    vec = frame_landmarks_to_feature_vector(
        pose_xyz=pose,
        pose_vis=vis,
        left_hand_xyz=lh,
        right_hand_xyz=None,
        face_xyz=face,
        left_handedness=0.95,
        right_handedness=0.0,
    )
    assert vec.shape == (FEATURE_DIM,)
    # Check modality masks at indices [-15:-11]: [lh=1, rh=0, pose=1, face=1]
    assert list(vec[-15:-11]) == [1.0, 0.0, 1.0, 1.0]
    # Handedness scores at [-17:-15]
    assert abs(vec[-17] - 0.95) < 1e-5
    assert vec[-16] == 0.0


def test_normalizer_fits_only_on_train_and_preserves_masks():
    rng = np.random.RandomState(42)
    seq1 = rng.randn(10, FEATURE_DIM).astype(np.float32)
    seq1[:, -17:] = 1.0
    seq2 = rng.randn(8, FEATURE_DIM).astype(np.float32)
    seq2[:, -17:] = 0.0

    stats = fit_normalizer([seq1, seq2])
    normed = apply_normalizer(seq2, stats)
    assert normed.shape == seq2.shape
    # Tail mask/handedness dims must remain exact
    assert np.allclose(normed[:, -17:], seq2[:, -17:])
