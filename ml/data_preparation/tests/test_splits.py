import json
from pathlib import Path

import pytest

from ml.data_preparation.splits import LeakageError, build_pilot_splits, verify_no_leakage


def _make_fake_index(tmp_path: Path):
    clips = []
    phrases = ["help me", "who are you", "do not hurt me"]
    for p_idx, phrase in enumerate(phrases):
        for r_idx in range(7):
            clips.append(
                {
                    "clip_id": f"clip_{p_idx:04d}_{r_idx:04d}",
                    "phrase_id": f"phrase_{p_idx:04d}",
                    "raw_label": phrase,
                    "gloss": phrase.upper(),
                    "source_relative_path": f"Videos_Sentence_Level/{phrase}/v{r_idx}.MP4",
                    "sha256": f"{p_idx:02d}{r_idx:02d}" * 16,
                    "group_id": f"sha256_{p_idx:02d}{r_idx:02d}",
                    "known_signer": None,
                    "decodable": True,
                    "review_status": "included",
                    "exclusion_reason": None,
                }
            )
    # Add 1 quarantined clip that must be excluded
    clips.append(
        {
            "clip_id": "clip_quarantined_1",
            "phrase_id": "phrase_0000",
            "raw_label": "help me",
            "gloss": "HELP ME",
            "source_relative_path": "Videos_Sentence_Level/help me/bad.MP4",
            "sha256": "ff" * 32,
            "group_id": "sha256_ffffffffffff",
            "known_signer": None,
            "decodable": True,
            "review_status": "quarantined",
            "exclusion_reason": "cross_label_sha256_conflict",
        }
    )

    idx_path = tmp_path / "corpus_index.json"
    idx_path.write_text(json.dumps({"clips": clips}), encoding="utf-8")
    conf_path = tmp_path / "conflict_report.json"
    conf_path.write_text(json.dumps({"cross_label_sha256_conflicts": [{"id": 1}]}), encoding="utf-8")
    return idx_path, conf_path, phrases


def test_build_pilot_splits_is_recording_disjoint_and_deterministic(tmp_path: Path):
    idx_path, conf_path, phrases = _make_fake_index(tmp_path)
    out1 = tmp_path / "splits1"
    out2 = tmp_path / "splits2"

    res1 = build_pilot_splits(idx_path, conf_path, out1, seed=42, target_phrases=phrases)
    res2 = build_pilot_splits(idx_path, conf_path, out2, seed=42, target_phrases=phrases)

    assert res1["split_strategy"] == "recording-disjoint"
    assert res1["signer_overlap_possible"] is True
    assert res1["total_eligible_recordings"] == 21
    assert res1["total_exclusions"] == 1
    assert res1["split_counts"] == {"test": 6, "train": 12, "val": 3}
    assert res1["assignments"] == res2["assignments"]


def test_verify_no_leakage_fails_on_shared_group():
    bad_assignments = [
        {"clip_id": "c1", "source_relative_path": "a/1.mp4", "group_id": "grp_same", "split": "train"},
        {"clip_id": "c2", "source_relative_path": "a/2.mp4", "group_id": "grp_same", "split": "test"},
    ]
    with pytest.raises(LeakageError):
        verify_no_leakage(bad_assignments, {"fold_0": ["c1"]})
