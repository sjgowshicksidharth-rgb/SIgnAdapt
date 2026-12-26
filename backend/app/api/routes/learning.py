from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.services.avatar_service import AvatarService
from app.services.catalog_service import MediaLookupError, get_catalog_service
from app.services.model_status_service import get_phrase_table

router = APIRouter(prefix="/api/v1/learning", tags=["Learning"])

_APPROVED_REVIEW_STATES = {"reviewed", "validated", "approved"}


def _build_learning_resource(
    item: Dict[str, Any],
    catalog,
    phrase_table,
    avatar_by_id: Dict[str, Any],
    is_reviewed: bool,
) -> Dict[str, Any]:
    clip_id = item.get("clip_id", "")
    phrase_id = item.get("phrase_id", "")
    asset_available = False
    asset_error: Optional[str] = None
    if clip_id:
        try:
            catalog.resolve_media_path(clip_id)
            asset_available = True
        except MediaLookupError as exc:
            asset_error = exc.message

    captions: Dict[str, Dict[str, Any]] = {
        "en": {
            "text": item.get("phrase", ""),
            "review_status": item.get("review_state", "awaiting_isl_review"),
        }
    }
    try:
        table_entry = phrase_table.get_by_phrase_id(phrase_id) if hasattr(phrase_table, "get_by_phrase_id") else None
        if table_entry:
            for code, meta in (table_entry.get("translations") or {}).items():
                if isinstance(meta, dict) and meta.get("text"):
                    captions[code] = {
                        "text": meta["text"],
                        "review_status": meta.get("review_status", "pending_bilingual_review"),
                    }
    except Exception:
        pass

    avatar_entry = avatar_by_id.get(phrase_id)
    avatar_validated = avatar_entry is not None

    return {
        "phrase_id": phrase_id,
        "clip_id": clip_id,
        "meaning": item.get("phrase", ""),
        "gloss": item.get("gloss"),
        "source_type": item.get("source_type", "human_dataset_reference"),
        "source_attribution": item.get(
            "source_attribution",
            "ISL-CSLRT Corpus — Elakkiya R & Natarajan B, Mendeley Data V1 (CC BY 4.0, DOI 10.17632/kcmpdxky7p.1)",
        ),
        "review_state": item.get("review_state", "awaiting_isl_review"),
        "review_label": item.get(
            "review_label",
            "Reviewed ISL lesson" if is_reviewed else "Dataset example · awaiting ISL review",
        ),
        "reviewed_by": item.get("reviewed_by"),
        "media_url": f"/api/v1/media/reference/{clip_id}" if clip_id else None,
        "asset_available": asset_available,
        "asset_error": asset_error,
        "captions": captions,
        "avatar_validated": avatar_validated,
        "avatar_plan": (
            {
                "id": avatar_entry.id,
                "phrase_id": avatar_entry.id,
                "caption": item.get("phrase", ""),
                "avatar_url": avatar_entry.avatar_url,
                "clips": [c.model_dump() for c in avatar_entry.clips],
                "review_status": "validated",
                "requires_facial_controls": avatar_entry.requires_facial_controls,
                "provenance": avatar_entry.provenance.model_dump(),
                "review": avatar_entry.review.model_dump() if avatar_entry.review else None,
            }
            if avatar_entry
            else None
        ),
        "duration_sec": item.get("duration_sec"),
        "is_reviewed_lesson": is_reviewed,
    }


@router.get("/resources")
def list_learning_resources(settings: Settings = Depends(get_settings)):
    """
    Return reviewed learner resources separately from unreviewed local review-workflow examples.
    Unreviewed dataset items never appear in `reviewed_resources`.
    """
    catalog = get_catalog_service(settings)
    listing = catalog.list_phrases()
    phrase_table = get_phrase_table(settings)

    avatar_by_id: Dict[str, Any] = {}
    try:
        approved_avatars, _ = AvatarService(settings).available_phrases()
        avatar_by_id = {entry.id: entry for entry in approved_avatars}
    except Exception:
        avatar_by_id = {}

    reviewed_resources: List[Dict[str, Any]] = []
    review_workflow_items: List[Dict[str, Any]] = []

    for item in listing.get("phrases", []):
        state = str(item.get("review_state", "")).strip().lower()
        reviewer = item.get("reviewed_by")
        is_reviewed = state in _APPROVED_REVIEW_STATES and bool(reviewer)
        resource = _build_learning_resource(item, catalog, phrase_table, avatar_by_id, is_reviewed)
        if is_reviewed:
            reviewed_resources.append(resource)
        else:
            review_workflow_items.append(resource)

    return {
        "reviewed_count": len(reviewed_resources),
        "review_workflow_count": len(review_workflow_items),
        "reviewed_resources": reviewed_resources,
        "review_workflow_items": review_workflow_items,
        "catalog_available": listing.get("available", False),
    }
