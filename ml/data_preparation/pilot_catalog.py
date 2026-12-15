import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

PILOT_PHRASES: List[str] = [
    "are you free today",
    "help me",
    "how old are you",
    "who are you",
    "you are welcome",
    "do not hurt me",
    "how can i help you",
    "comb your hair",
    "you can do it",
    "why are you angry",
]


def build_pilot_catalog(
    corpus_index_path: Path,
    output_path: Path,
) -> Dict[str, Any]:
    """
    Select one decodable, uncontested, preferably workbook-linked clip per pilot phrase
    from the Stage 4A corpus_index.json, and record all excluded/non-selected variants.
    """
    index_data = json.loads(corpus_index_path.read_text(encoding="utf-8"))
    clips: List[Dict[str, Any]] = index_data.get("clips", [])

    selected_items: List[Dict[str, Any]] = []
    exclusions: List[Dict[str, Any]] = []

    for phrase in PILOT_PHRASES:
        norm_target = phrase.strip().lower()
        candidates = [
            c for c in clips if c.get("raw_label", "").strip().lower() == norm_target
        ]

        eligible = [
            c
            for c in candidates
            if c.get("decodable") is True and c.get("review_status") == "included"
        ]
        ineligible = [c for c in candidates if c not in eligible]

        for bad in ineligible:
            exclusions.append(
                {
                    "phrase": phrase,
                    "clip_id": bad.get("clip_id"),
                    "source_relative_path": bad.get("source_relative_path"),
                    "reason": bad.get("exclusion_reason") or f"review_status:{bad.get('review_status')}",
                }
            )

        # Prefer workbook-linked ('exact'), then deterministic relative path order
        eligible.sort(
            key=lambda c: (
                0 if c.get("metadata_match") == "exact" else 1,
                c.get("source_relative_path", ""),
            )
        )

        if not eligible:
            exclusions.append(
                {
                    "phrase": phrase,
                    "clip_id": None,
                    "source_relative_path": None,
                    "reason": "no_eligible_decodable_uncontested_clip",
                }
            )
            continue

        chosen = eligible[0]
        for extra in eligible[1:]:
            exclusions.append(
                {
                    "phrase": phrase,
                    "clip_id": extra.get("clip_id"),
                    "source_relative_path": extra.get("source_relative_path"),
                    "reason": "additional_variant_not_selected_for_single_clip_pilot",
                }
            )

        selected_items.append(
            {
                "phrase_id": chosen["phrase_id"],
                "clip_id": chosen["clip_id"],
                "phrase": phrase,
                "raw_label": chosen["raw_label"],
                "gloss": chosen.get("gloss"),
                "aliases": [],
                "source_relative_path": chosen["source_relative_path"],
                "metadata_match": chosen.get("metadata_match"),
                "sha256": chosen.get("sha256"),
                "mp4_brand": chosen.get("mp4_brand"),
                "fps": chosen.get("fps"),
                "width": chosen.get("width"),
                "height": chosen.get("height"),
                "duration_sec": chosen.get("duration_sec"),
                "source_type": "human_dataset_reference",
                "review_state": "awaiting_isl_review",
                "review_label": "Dataset example · awaiting ISL review",
                "reviewed_by": None,
                "catalog_scope": "local_review_view",
            }
        )

    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_index": str(corpus_index_path),
        "catalog_scope": "local_review_view",
        "note": (
            "Pilot review vocabulary (10 phrases, 1 uncontested decodable clip each). "
            "All items remain 'Dataset example · awaiting ISL review'; learner catalog is reserved for reviewed material."
        ),
        "pilot_phrases_count": len(selected_items),
        "items": selected_items,
        "exclusions_count": len(exclusions),
        "exclusions": exclusions,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def main(argv: Optional[List[str]] = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    default_index = repo_root / "data" / "processed" / "isl_cslrt_audit" / "corpus_index.json"
    default_out = repo_root / "data" / "processed" / "isl_cslrt_audit" / "pilot_catalog.json"

    parser = argparse.ArgumentParser(description="Build Phase 4B 10-phrase pilot reference-video catalog.")
    parser.add_argument("--index", default=str(default_index), help="Path to Stage 4A corpus_index.json")
    parser.add_argument("--output", default=str(default_out), help="Output path for pilot_catalog.json")
    args = parser.parse_args(argv)

    result = build_pilot_catalog(Path(args.index), Path(args.output))
    print(
        json.dumps(
            {
                "pilot_phrases_count": result["pilot_phrases_count"],
                "exclusions_count": result["exclusions_count"],
                "items": [
                    {
                        "phrase": item["phrase"],
                        "phrase_id": item["phrase_id"],
                        "clip_id": item["clip_id"],
                        "metadata_match": item["metadata_match"],
                        "review_label": item["review_label"],
                    }
                    for item in result["items"]
                ],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
