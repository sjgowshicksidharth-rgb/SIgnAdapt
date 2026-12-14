import argparse
import csv
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ml.data_preparation.config import (
    AUDIT_SCHEMA_VERSION,
    IGNORED_FILENAMES,
    IMAGE_EXTENSIONS,
    PROVENANCE_INFO,
    VIDEO_EXTENSIONS,
    AuditConfig,
)
from ml.data_preparation.media_inspector import frame_signature_mad, inspect_video_file
from ml.data_preparation.metadata_loader import (
    load_corpus_metadata,
    make_comparison_key,
    make_label_comparison_key,
)


_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _stable_id(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_{digest}"


def _alnum_skeleton(text: str) -> str:
    return _NON_ALNUM_RE.sub("", text.lower())


def _scan_directory(
    base_dir: Path,
    dataset_root: Path,
    allowed_exts: set,
) -> Dict[str, Any]:
    """Walk base_dir read-only, ignoring Thumbs.db and keeping exact filenames."""
    files: List[Dict[str, Any]] = []
    folders_with_files = set()
    ignored_files: List[str] = []
    other_files: List[str] = []

    if not base_dir.is_dir():
        return {
            "exists": False,
            "files": files,
            "folder_count": 0,
            "folders": [],
            "ignored_files": ignored_files,
            "other_files": other_files,
        }

    for root, _dirs, filenames in os.walk(base_dir):
        root_path = Path(root)
        for fname in sorted(filenames):
            if fname.lower() in IGNORED_FILENAMES:
                ignored_files.append((root_path / fname).relative_to(dataset_root).as_posix())
                continue
            full_path = root_path / fname
            rel_path = full_path.relative_to(dataset_root).as_posix()
            ext = full_path.suffix.lower()
            if ext in allowed_exts:
                rel_to_base = full_path.relative_to(base_dir)
                top_folder = rel_to_base.parts[0] if len(rel_to_base.parts) > 1 else ""
                if top_folder:
                    folders_with_files.add(top_folder)
                files.append(
                    {
                        "abs_path": full_path,
                        "rel_path": rel_path,
                        "comparison_key": make_comparison_key(rel_path),
                        "top_folder": top_folder,
                        "filename": fname,
                    }
                )
            else:
                other_files.append(rel_path)

    files.sort(key=lambda x: x["rel_path"])
    return {
        "exists": True,
        "files": files,
        "folder_count": len(folders_with_files),
        "folders": sorted(folders_with_files),
        "ignored_files": sorted(ignored_files),
        "other_files": sorted(other_files),
    }


def _find_comparison_collisions(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_key: Dict[str, List[str]] = defaultdict(list)
    for item in items:
        by_key[item["comparison_key"]].append(item["rel_path"])
    return [
        {"comparison_key": key, "paths": paths}
        for key, paths in sorted(by_key.items())
        if len(paths) > 1
    ]


def _detect_potential_alternate_encodings(
    records: List[Dict[str, Any]],
    signatures: Dict[str, List[List[int]]],
    duration_tolerance_sec: float = 0.25,
    mad_threshold: float = 1.0,
) -> List[Dict[str, Any]]:
    """Find pairs with different SHA-256 but matching duration/dimensions and similar sampled frames."""
    decodable = [r for r in records if r["decodable"] and r["duration_sec"] is not None]
    candidates: List[Dict[str, Any]] = []

    for i in range(len(decodable)):
        a = decodable[i]
        sig_a = signatures.get(a["clip_id"], [])
        if not sig_a:
            continue
        for j in range(i + 1, len(decodable)):
            b = decodable[j]
            if a["sha256"] == b["sha256"]:
                continue
            if abs(a["duration_sec"] - b["duration_sec"]) > duration_tolerance_sec:
                continue
            sig_b = signatures.get(b["clip_id"], [])
            mad = frame_signature_mad(sig_a, sig_b)
            if mad is not None and mad <= mad_threshold:
                candidates.append(
                    {
                        "clip_a": a["clip_id"],
                        "path_a": a["source_relative_path"],
                        "label_a": a["raw_label"],
                        "brand_a": a["mp4_brand"],
                        "duration_a": a["duration_sec"],
                        "clip_b": b["clip_id"],
                        "path_b": b["source_relative_path"],
                        "label_b": b["raw_label"],
                        "brand_b": b["mp4_brand"],
                        "duration_b": b["duration_sec"],
                        "cross_label": a["raw_label"] != b["raw_label"],
                        "sampled_frame_mad": mad,
                    }
                )
    return candidates


def run_audit(config: AuditConfig) -> Dict[str, Any]:
    if not config.dataset_root.is_dir():
        raise FileNotFoundError(f"Dataset root does not exist: {config.dataset_root}")

    metadata = load_corpus_metadata(config.dataset_root)

    # 1. Scan media directories
    video_scan = _scan_directory(config.dataset_root / "Videos_Sentence_Level", config.dataset_root, VIDEO_EXTENSIONS)
    sent_frame_scan = _scan_directory(config.dataset_root / "Frames_Sentence_Level", config.dataset_root, IMAGE_EXTENSIONS)
    word_frame_scan = _scan_directory(config.dataset_root / "Frames_Word_Level", config.dataset_root, IMAGE_EXTENSIONS)

    # 2. Gloss lookup & shared-gloss / candidate-alias analysis
    gloss_by_key = {}
    gloss_to_sentences: Dict[str, List[str]] = defaultdict(list)
    gloss_by_skeleton: Dict[str, List[Dict[str, str]]] = defaultdict(list)

    for entry in metadata.gloss_entries:
        gloss_by_key[entry.sentence_key] = entry
        gloss_to_sentences[entry.gloss].append(entry.sentence)
        gloss_by_skeleton[_alnum_skeleton(entry.sentence)].append(
            {"sentence": entry.sentence, "gloss": entry.gloss}
        )

    shared_glosses = [
        {"gloss": gloss, "sentences": sorted(sents)}
        for gloss, sents in sorted(gloss_to_sentences.items())
        if len(sents) > 1
    ]

    # 3. Video workbook matching
    workbook_by_exact = {row.rel_path: row for row in metadata.video_rows}
    workbook_by_key: Dict[str, List[Any]] = defaultdict(list)
    for row in metadata.video_rows:
        workbook_by_key[row.comparison_key].append(row)

    video_disk_paths = {item["rel_path"] for item in video_scan["files"]}
    video_disk_keys = {item["comparison_key"] for item in video_scan["files"]}

    missing_workbook_videos = [
        {"row": row.row_number, "sentence": row.sentence, "rel_path": row.rel_path}
        for row in metadata.video_rows
        if row.rel_path not in video_disk_paths and row.comparison_key not in video_disk_keys
    ]

    # 4. Sentence-frame & word-frame XLSX path checks
    sent_frame_disk_paths = {item["rel_path"] for item in sent_frame_scan["files"]}
    sent_frame_disk_keys = {item["comparison_key"] for item in sent_frame_scan["files"]}
    sent_frame_mismatches = []
    for row in metadata.sentence_frame_rows:
        if row.rel_path not in sent_frame_disk_paths:
            sent_frame_mismatches.append(
                {
                    "row": row.row_number,
                    "label": row.label,
                    "rel_path": row.rel_path,
                    "comparison_key_matches_disk": row.comparison_key in sent_frame_disk_keys,
                }
            )

    word_frame_disk_paths = {item["rel_path"] for item in word_frame_scan["files"]}
    word_frame_mismatches = [
        {"row": row.row_number, "label": row.label, "rel_path": row.rel_path}
        for row in metadata.word_frame_rows
        if row.rel_path not in word_frame_disk_paths
    ]

    # 5. Candidate aliases between video folder labels and gloss CSV sentences
    candidate_aliases: List[Dict[str, Any]] = []
    seen_alias_pairs = set()
    for folder in video_scan["folders"]:
        folder_key = make_label_comparison_key(folder)
        if folder_key not in gloss_by_key:
            skel = _alnum_skeleton(folder)
            matches = gloss_by_skeleton.get(skel, [])
            for m in matches:
                pair = (folder, m["sentence"])
                if pair not in seen_alias_pairs:
                    seen_alias_pairs.add(pair)
                    candidate_aliases.append(
                        {
                            "folder_label": folder,
                            "annotation_sentence": m["sentence"],
                            "gloss": m["gloss"],
                            "reason": "alphanumeric_skeleton_match_without_exact_label_match",
                        }
                    )

    # 6. Inspect every video file (SHA-256, MP4 ftyp header, OpenCV media inspection)
    records: List[Dict[str, Any]] = []
    signatures: Dict[str, List[List[int]]] = {}
    header_counts: Counter = Counter()

    for item in video_scan["files"]:
        rel_path = item["rel_path"]
        raw_label = item["top_folder"] or ""
        clip_id = _stable_id("clip", rel_path)
        phrase_id = _stable_id("phrase", raw_label.strip().lower())

        wb_match = workbook_by_exact.get(rel_path)
        if wb_match:
            metadata_match = "exact"
        elif item["comparison_key"] in workbook_by_key:
            metadata_match = "comparison_key"
            wb_match = workbook_by_key[item["comparison_key"]][0]
        else:
            metadata_match = "unlisted"

        label_key = make_label_comparison_key(raw_label)
        gloss_entry = gloss_by_key.get(label_key)
        if not gloss_entry:
            skel_matches = gloss_by_skeleton.get(_alnum_skeleton(raw_label), [])
            if len(skel_matches) == 1:
                gloss_val = skel_matches[0]["gloss"]
            else:
                gloss_val = None
        else:
            gloss_val = gloss_entry.gloss

        media = inspect_video_file(
            item["abs_path"],
            sample_frames_count=config.sample_frames_count,
            skip_media_decode=config.skip_media_decode,
        )
        header_counts[media.mp4_brand] += 1
        if media.sampled_frame_signature:
            signatures[clip_id] = media.sampled_frame_signature

        records.append(
            {
                "clip_id": clip_id,
                "phrase_id": phrase_id,
                "source_relative_path": rel_path,
                "comparison_key": item["comparison_key"],
                "raw_label": raw_label,
                "gloss": gloss_val,
                "metadata_match": metadata_match,
                "sha256": media.sha256,
                "group_id": f"sha256_{media.sha256[:12]}",
                "known_signer": None,
                "file_size_bytes": media.file_size_bytes,
                "mp4_brand": media.mp4_brand,
                "decodable": media.decodable,
                "fps": media.fps,
                "width": media.width,
                "height": media.height,
                "frame_count": media.frame_count,
                "duration_sec": media.duration_sec,
                "decode_error": media.decode_error,
                "review_status": "pending",
                "exclusion_reason": None,
            }
        )

    # 7. Resolve exact SHA-256 duplicates and cross-label conflicts
    by_hash: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_hash[rec["sha256"]].append(rec)

    cross_label_conflicts: List[Dict[str, Any]] = []
    same_label_duplicates: List[Dict[str, Any]] = []

    for sha, group in sorted(by_hash.items()):
        distinct_labels = sorted({r["raw_label"] for r in group})
        if len(distinct_labels) > 1:
            # Quarantine ALL unresolved cross-label conflicts
            for r in group:
                r["review_status"] = "quarantined"
                r["exclusion_reason"] = "cross_label_sha256_conflict"
            cross_label_conflicts.append(
                {
                    "sha256": sha,
                    "group_id": group[0]["group_id"],
                    "labels": distinct_labels,
                    "clips": [
                        {"clip_id": r["clip_id"], "path": r["source_relative_path"], "raw_label": r["raw_label"]}
                        for r in group
                    ],
                }
            )
        elif len(group) > 1:
            # Count same-label copies once: keep canonical first clip (preferring decodable + exact metadata)
            ordered = sorted(
                group,
                key=lambda r: (
                    0 if (r["decodable"] or config.skip_media_decode) else 1,
                    0 if r["metadata_match"] == "exact" else 1,
                    r["source_relative_path"],
                ),
            )
            canonical = ordered[0]
            if not canonical["decodable"] and not config.skip_media_decode:
                canonical["review_status"] = "excluded"
                canonical["exclusion_reason"] = "undecodable_media"
            else:
                canonical["review_status"] = "included"
                canonical["exclusion_reason"] = None

            for dup in ordered[1:]:
                dup["review_status"] = "excluded"
                dup["exclusion_reason"] = "same_label_duplicate"

            same_label_duplicates.append(
                {
                    "sha256": sha,
                    "group_id": group[0]["group_id"],
                    "raw_label": distinct_labels[0],
                    "canonical_clip_id": canonical["clip_id"],
                    "canonical_path": canonical["source_relative_path"],
                    "duplicate_clips": [
                        {"clip_id": d["clip_id"], "path": d["source_relative_path"]} for d in ordered[1:]
                    ],
                }
            )
        else:
            r = group[0]
            if not r["decodable"] and not config.skip_media_decode:
                r["review_status"] = "excluded"
                r["exclusion_reason"] = "undecodable_media"
            else:
                r["review_status"] = "included"
                r["exclusion_reason"] = None

    # 8. Potential alternate encodings
    potential_alt_encodings = _detect_potential_alternate_encodings(records, signatures)

    # 9. Summary & exclusions breakdown
    review_counts = Counter(r["review_status"] for r in records)
    exclusion_counts = Counter(r["exclusion_reason"] for r in records if r["exclusion_reason"])
    metadata_match_counts = Counter(r["metadata_match"] for r in records)

    video_collisions = _find_comparison_collisions(video_scan["files"])
    sent_frame_collisions = _find_comparison_collisions(sent_frame_scan["files"])
    word_frame_collisions = _find_comparison_collisions(word_frame_scan["files"])

    summary = {
        "schema_version": config.schema_version,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_root": str(config.dataset_root),
        "provenance": PROVENANCE_INFO,
        "filesystem_counts": {
            "sentence_mp4_files": len(video_scan["files"]),
            "sentence_mp4_folders": video_scan["folder_count"],
            "sentence_jpg_files": len(sent_frame_scan["files"]),
            "sentence_jpg_folders": sent_frame_scan["folder_count"],
            "word_jpg_files": len(word_frame_scan["files"]),
            "word_jpg_folders": word_frame_scan["folder_count"],
            "ignored_thumbs_db_count": (
                len(video_scan["ignored_files"])
                + len(sent_frame_scan["ignored_files"])
                + len(word_frame_scan["ignored_files"])
            ),
        },
        "metadata_counts": {
            "gloss_csv_rows": len(metadata.gloss_entries),
            "workbook_video_rows": len(metadata.video_rows),
            "workbook_sentence_frame_rows": len(metadata.sentence_frame_rows),
            "workbook_word_frame_rows": len(metadata.word_frame_rows),
            "listed_videos_matched_on_disk": metadata_match_counts["exact"] + metadata_match_counts["comparison_key"],
            "unlisted_videos_on_disk": metadata_match_counts["unlisted"],
            "missing_workbook_videos": len(missing_workbook_videos),
            "sentence_frame_path_mismatches": len(sent_frame_mismatches),
            "word_frame_path_mismatches": len(word_frame_mismatches),
            "malformed_metadata_rows": len(metadata.malformed_rows),
        },
        "media_and_conflict_counts": {
            "mp4_header_brands": dict(sorted(header_counts.items())),
            "decodable_videos": sum(1 for r in records if r["decodable"]),
            "undecodable_videos": sum(1 for r in records if not r["decodable"]),
            "review_status_counts": dict(sorted(review_counts.items())),
            "exclusion_reason_counts": dict(sorted(exclusion_counts.items())),
            "cross_label_sha256_conflict_groups": len(cross_label_conflicts),
            "same_label_sha256_duplicate_groups": len(same_label_duplicates),
            "potential_alternate_encoding_pairs": len(potential_alt_encodings),
            "comparison_key_collisions": {
                "videos": len(video_collisions),
                "sentence_frames": len(sent_frame_collisions),
                "word_frames": len(word_frame_collisions),
            },
        },
        "notes": [
            "MP4 container headers (e.g. mp42 vs isom) do not establish signer identity.",
            "known_signer is set to null for all clips; signer identity is never inferred from folder numbers, filenames, or row order.",
        ],
    }

    conflict_report = {
        "schema_version": config.schema_version,
        "cross_label_sha256_conflicts": cross_label_conflicts,
        "same_label_sha256_duplicates": same_label_duplicates,
        "potential_alternate_encodings": potential_alt_encodings,
        "comparison_key_collisions": {
            "videos": video_collisions,
            "sentence_frames": sent_frame_collisions,
            "word_frames": word_frame_collisions,
        },
        "missing_workbook_videos": missing_workbook_videos,
        "sentence_frame_path_mismatches": sent_frame_mismatches,
        "word_frame_path_mismatches": word_frame_mismatches,
        "malformed_metadata_rows": metadata.malformed_rows,
        "missing_metadata_files": metadata.missing_metadata_files,
    }

    alias_report = {
        "schema_version": config.schema_version,
        "candidate_folder_aliases": candidate_aliases,
        "shared_gloss_distinct_sentences": shared_glosses,
    }

    # 10. Write outputs under ignored data/processed/
    config.output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(config.output_dir / "corpus_index.json", {"schema_version": config.schema_version, "clips": records})
    _write_index_csv(config.output_dir / "corpus_index.csv", records)
    _write_json(config.output_dir / "conflict_report.json", conflict_report)
    _write_json(config.output_dir / "candidate_aliases.json", alias_report)
    _write_json(config.output_dir / "audit_summary.json", summary)
    _write_provenance_md(config.output_dir / "PROVENANCE.md", summary)

    return {
        "summary": summary,
        "conflict_report": conflict_report,
        "candidate_aliases": alias_report,
        "clips": records,
    }


def _write_json(path: Path, payload: Any) -> None:
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)


def _write_index_csv(path: Path, records: List[Dict[str, Any]]) -> None:
    fieldnames = [
        "clip_id",
        "phrase_id",
        "source_relative_path",
        "comparison_key",
        "raw_label",
        "gloss",
        "metadata_match",
        "sha256",
        "group_id",
        "known_signer",
        "file_size_bytes",
        "mp4_brand",
        "decodable",
        "fps",
        "width",
        "height",
        "frame_count",
        "duration_sec",
        "decode_error",
        "review_status",
        "exclusion_reason",
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in records:
            writer.writerow(row)


def _write_provenance_md(path: Path, summary: Dict[str, Any]) -> None:
    prov = summary["provenance"]
    fs = summary["filesystem_counts"]
    mc = summary["metadata_counts"]
    cc = summary["media_and_conflict_counts"]
    content = f"""# ISL-CSLRT Corpus Provenance & Audit Summary

- **Dataset:** {prov["dataset_name"]}
- **Authors:** {prov["authors"]}
- **Source:** {prov["repository"]} (`DOI: {prov["doi"]}`)
- **License:** {prov["license"]}
- **Publication Reference:** {prov["reference_url"]}
- **Audit Schema Version:** `{summary["schema_version"]}`

## Observed Corpus Counts vs. Publication Reference

| Metric | Observed Copy | Publication Reference |
|---|---|---|
| Sentence MP4 videos | {fs["sentence_mp4_files"]} (in {fs["sentence_mp4_folders"]} folders) | {prov["publication_claims"]["videos"]} |
| Sentence JPG frames | {fs["sentence_jpg_files"]} (in {fs["sentence_jpg_folders"]} folders) | {prov["publication_claims"]["sentence_frames"]} |
| Word JPG images | {fs["word_jpg_files"]} (in {fs["word_jpg_folders"]} folders) | {prov["publication_claims"]["word_images"]} |
| Gloss CSV rows | {mc["gloss_csv_rows"]} | {prov["publication_claims"]["sentences"]} |
| Listed vs. unlisted videos | {mc["listed_videos_matched_on_disk"]} listed / {mc["unlisted_videos_on_disk"]} unlisted | — |

## Cleaning & Quarantine Decisions
- **Cross-label SHA-256 conflicts quarantined:** {cc["cross_label_sha256_conflict_groups"]} hash groups
- **Same-label SHA-256 duplicate groups (counted once):** {cc["same_label_sha256_duplicate_groups"]} hash groups
- **Review status counts:** `{json.dumps(cc["review_status_counts"])}`
- **Exclusion reasons:** `{json.dumps(cc["exclusion_reason_counts"])}`
- **MP4 container brands:** `{json.dumps(cc["mp4_header_brands"])}` (container brands do not establish signer identity)
- **Signer identity:** `known_signer` is `null` for all clips; never inferred from folder numbers, filenames, or row order.
"""
    path.write_text(content, encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline audit and cleaning CLI for the read-only ISL-CSLRT corpus."
    )
    parser.add_argument(
        "--dataset-root",
        default=None,
        help="Path to read-only ISL_CSLRT_Corpus directory (defaults to SIGNADAPT_DATASET_ROOT).",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Output directory under data/processed/ (defaults to data/processed/isl_cslrt_audit).",
    )
    parser.add_argument(
        "--skip-media-decode",
        action="store_true",
        help="Skip OpenCV video decoding (useful for fast synthetic metadata tests).",
    )
    args = parser.parse_args(argv)

    config = AuditConfig.from_env(
        dataset_root=args.dataset_root,
        output_dir=args.output_dir,
        skip_media_decode=args.skip_media_decode,
    )
    result = run_audit(config)
    print(json.dumps(result["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
