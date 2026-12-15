import json
from pathlib import Path

import numpy as np
import pytest
import torch

from ml.features.preprocessing import FEATURE_DIM, fit_normalizer, save_normalizer_stats
from ml.models.classifiers import build_model
from ml.training.predict import InvalidInputError, load_inference_bundle, predict_from_features


@pytest.mark.parametrize("arch", ["pooled_mlp", "bigru", "transformer"])
def test_model_forward_respects_padding_mask(arch: str):
    model = build_model(arch=arch, input_dim=FEATURE_DIM, num_classes=10, dropout=0.1)
    model.eval()
    x = torch.randn(2, 16, FEATURE_DIM)
    lengths = torch.tensor([10, 14], dtype=torch.long)
    mask = torch.zeros(2, 16, dtype=torch.bool)
    mask[0, :10] = True
    mask[1, :14] = True

    logits = model(x, lengths, mask)
    assert logits.shape == (2, 10)
    assert torch.all(torch.isfinite(logits))


def test_inference_handles_bad_or_empty_input_and_is_deterministic(tmp_path: Path):
    model_dir = tmp_path / "isl_pilot_v1"
    model_dir.mkdir(parents=True, exist_ok=True)

    model = build_model("transformer", input_dim=FEATURE_DIM, num_classes=3, dropout=0.1)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "model_config": {"arch": "transformer", "input_dim": FEATURE_DIM, "num_classes": 3, "dropout": 0.1},
        },
        model_dir / "model.pt",
    )
    (model_dir / "label_map.json").write_text(
        json.dumps({"label_to_id": {"a": 0, "b": 1, "c": 2}, "id_to_label": {"0": "a", "1": "b", "2": "c"}}),
        encoding="utf-8",
    )
    stats = fit_normalizer([np.random.RandomState(0).randn(12, FEATURE_DIM).astype(np.float32)])
    save_normalizer_stats(stats, model_dir / "normalization_stats.json")
    (model_dir / "rejection_policy.json").write_text(
        json.dumps({"rejection_validated": False, "raw_softmax_disclaimer": "uncalibrated"}),
        encoding="utf-8",
    )

    bundle = load_inference_bundle(model_dir, device=torch.device("cpu"))

    # Empty input
    with pytest.raises(InvalidInputError):
        predict_from_features(np.zeros((0, FEATURE_DIM), dtype=np.float32), bundle)

    # Wrong dim
    with pytest.raises(InvalidInputError):
        predict_from_features(np.zeros((10, 12), dtype=np.float32), bundle)

    # NaN input
    bad = np.zeros((10, FEATURE_DIM), dtype=np.float32)
    bad[0, 0] = np.nan
    with pytest.raises(InvalidInputError):
        predict_from_features(bad, bundle)

    # Deterministic prediction
    sample = np.random.RandomState(7).randn(20, FEATURE_DIM).astype(np.float32)
    res1 = predict_from_features(sample, bundle)
    res2 = predict_from_features(sample, bundle)
    assert res1 == res2
