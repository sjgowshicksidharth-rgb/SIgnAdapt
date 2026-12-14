import json
from pathlib import Path

import openpyxl
import pytest

from ml.data_preparation.audit import run_audit
from ml.data_preparation.config import AuditConfig


def _build_synthetic_corpus(root: Path) -> None:
    csv_dir = root / "corpus_csv_files"
    csv_dir.mkdir(parents=True, exist_ok=True)

    # 1. Gloss CSV with quoted commas, shared gloss, and a malformed row
    gloss_csv = csv_dir / "ISL Corpus sign glosses.csv"
    gloss_csv.write_text(
        "\n".join(
            [
                "Sentence,SIGN GLOSSES",
                '"you do anything, i do not care","YOU DO ANYTHING, I DO NOT CARE"',
                "what are you doing,WHAT YOU DO",
                "what do you do,WHAT YOU DO",
                "which college school are you from,WHICH COLLEGE SCHOOL YOU FROM",
                "malformed_single_column_row",
            ]
        ),
        encoding="utf-8",
    )

    # 2. Video workbook with exact match, missing file, and incomplete row
    wb_vid = openpyxl.Workbook()
    ws_vid = wb_vid.active
    ws_vid.append(["Sentences", "File location"])
    ws_vid.append(["what are you doing", r"ISL_CSLRT_Corpus\Videos_Sentence_Level\what are you doing\clip1.MP4"])
    ws_vid.append(["what do you do", r"ISL_CSLRT_Corpus\Videos_Sentence_Level\what do you do\missing.mp4"])
    ws_vid.append(["incomplete row", None])
    wb_vid.save(csv_dir / "ISL_CSLRT_Corpus details.xlsx")

    # 3. Frame & word workbooks
    wb_frame = openpyxl.Workbook()
    ws_frame = wb_frame.active
    ws_frame.append(["Sentence", "Frames path"])
    ws_frame.append(["what are you doing", r"ISL_CSLRT_Corpus\Frames_Sentence_Level\what are you doing\1\f01.jpg"])
    wb_frame.save(csv_dir / "ISL_CSLRT_Corpus_frame_details.xlsx")

    wb_word = openpyxl.Workbook()
    ws_word = wb_word.active
    ws_word.append(["Word", "Frames path"])
    ws_word.append(["WHAT", r"ISL_CSLRT_Corpus\Frames_Word_Level\WHAT\WHAT (1).jpg"])
    wb_word.save(csv_dir / "ISL_CSLRT_Corpus_word_details.xlsx")

    # 4. Filesystem videos:
    # - Thumbs.db (ignored)
    # - Repeated spaces distinguishing two real files (comparison-key collision)
    # - Same-label duplicate (identical bytes)
    # - Cross-label conflict (identical bytes across two labels)
    # - Candidate alias folder: "which collegeschool are you from"
    vid_base = root / "Videos_Sentence_Level"
    (vid_base / "what are you doing").mkdir(parents=True, exist_ok=True)
    (vid_base / "what are you doing" / "Thumbs.db").write_bytes(b"thumbs")
    (vid_base / "what are you doing" / "clip1.MP4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"unique-1")
    (vid_base / "what are you doing" / "clip1_copy.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"unique-1")
    (vid_base / "what are you doing" / "clip 2.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"space-single")
    (vid_base / "what are you doing" / "clip  2.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"space-double")

    (vid_base / "what do you do").mkdir(parents=True, exist_ok=True)
    (vid_base / "what do you do" / "conflict_a.MP4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"cross-label-bytes")

    (vid_base / "which collegeschool are you from").mkdir(parents=True, exist_ok=True)
    (vid_base / "which collegeschool are you from" / "conflict_b.mp4").write_bytes(
        b"\x00\x00\x00\x18ftypmp42" + b"cross-label-bytes"
    )

    # 5. Frames
    sf_dir = root / "Frames_Sentence_Level" / "what are you doing" / "1"
    sf_dir.mkdir(parents=True, exist_ok=True)
    (sf_dir / "f01.jpg").write_bytes(b"jpg-bytes")
    (sf_dir / "Thumbs.db").write_bytes(b"thumbs")

    wf_dir = root / "Frames_Word_Level" / "WHAT"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "WHAT (1).jpg").write_bytes(b"jpg-word")


def test_synthetic_audit_handles_conflicts_duplicates_collisions_malformed_and_stable_ids(tmp_path: Path):
    corpus_root = tmp_path / "corpus"
    out_dir = tmp_path / "out"
    _build_synthetic_corpus(corpus_root)

    cfg = AuditConfig(dataset_root=corpus_root, output_dir=out_dir, skip_media_decode=True)
    res1 = run_audit(cfg)
    res2 = run_audit(cfg)

    summary = res1["summary"]
    conflicts = res1["conflict_report"]
    aliases = res1["candidate_aliases"]

    # Counts & Thumbs.db ignored
    assert summary["filesystem_counts"]["sentence_mp4_files"] == 6
    assert summary["filesystem_counts"]["ignored_thumbs_db_count"] == 2
    assert summary["metadata_counts"]["missing_workbook_videos"] == 1
    assert summary["metadata_counts"]["malformed_metadata_rows"] == 2  # 1 CSV + 1 XLSX

    # Comparison-key collision from repeated spaces ("clip 2.mp4" vs "clip  2.mp4")
    assert summary["media_and_conflict_counts"]["comparison_key_collisions"]["videos"] == 1

    # Same-label duplicate counted once, cross-label conflict quarantined
    assert summary["media_and_conflict_counts"]["same_label_sha256_duplicate_groups"] == 1
    assert summary["media_and_conflict_counts"]["cross_label_sha256_conflict_groups"] == 1

    by_path = {c["source_relative_path"]: c for c in res1["clips"]}
    assert by_path["Videos_Sentence_Level/what are you doing/clip1.MP4"]["review_status"] == "included"
    assert by_path["Videos_Sentence_Level/what are you doing/clip1_copy.mp4"]["review_status"] == "excluded"
    assert by_path["Videos_Sentence_Level/what are you doing/clip1_copy.mp4"]["exclusion_reason"] == "same_label_duplicate"
    assert by_path["Videos_Sentence_Level/what do you do/conflict_a.MP4"]["review_status"] == "quarantined"
    assert by_path["Videos_Sentence_Level/which collegeschool are you from/conflict_b.mp4"]["review_status"] == "quarantined"
    assert by_path["Videos_Sentence_Level/what are you doing/clip1.MP4"]["known_signer"] is None

    # Distinct phrase IDs for shared gloss "WHAT YOU DO"
    assert len(aliases["shared_gloss_distinct_sentences"]) == 1
    assert by_path["Videos_Sentence_Level/what are you doing/clip1.MP4"]["phrase_id"] != (
        by_path["Videos_Sentence_Level/what do you do/conflict_a.MP4"]["phrase_id"]
    )

    # Candidate alias detected
    assert any(
        a["folder_label"] == "which collegeschool are you from"
        and a["annotation_sentence"] == "which college school are you from"
        for a in aliases["candidate_folder_aliases"]
    )

    # Stable IDs across rerun
    ids1 = [(c["source_relative_path"], c["clip_id"], c["phrase_id"], c["group_id"]) for c in res1["clips"]]
    ids2 = [(c["source_relative_path"], c["clip_id"], c["phrase_id"], c["group_id"]) for c in res2["clips"]]
    assert ids1 == ids2

    # Output files exist
    for fname in ("corpus_index.json", "corpus_index.csv", "conflict_report.json", "candidate_aliases.json", "audit_summary.json", "PROVENANCE.md"):
        assert (out_dir / fname).is_file()
