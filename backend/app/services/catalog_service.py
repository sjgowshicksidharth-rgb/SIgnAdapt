import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings


_CLIP_ID_RE = re.compile(r"^clip_[0-9a-f]{12}$")
_MULTI_SPACE_RE = re.compile(r"\s+")
_TRAILING_PUNCT_RE = re.compile(r"[.!?]+$")


class MediaLookupError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def normalize_lookup_key(text: str) -> str:
    """
    Normalize text for whole-phrase matching:
    - Collapse whitespace and lowercase
    - Strip trailing sentence-end punctuation (.!?) only
    Never discards words, negation, names, or numbers.
    """
    collapsed = _MULTI_SPACE_RE.sub(" ", text.strip().lower())
    return _TRAILING_PUNCT_RE.sub("", collapsed).strip()


@dataclass
class PhraseLookupResult:
    matched: bool
    match_type: str  # "exact_phrase" | "explicit_alias" | "unmatched"
    item: Optional[Dict[str, Any]] = None


class PilotCatalogService:
    """Loads the Phase 4B pilot review catalog and resolves opaque clip IDs safely."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._catalog_data: Optional[Dict[str, Any]] = None
        self._items_by_clip_id: Dict[str, Dict[str, Any]] = {}
        self._items_by_phrase: Dict[str, Dict[str, Any]] = {}
        self._items_by_alias: Dict[str, Dict[str, Any]] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        raw_catalog = (self.settings.pilot_catalog_path or "").strip()
        catalog_path = (
            Path(raw_catalog)
            if raw_catalog
            else Path(__file__).resolve().parents[3]
            / "data"
            / "processed"
            / "isl_cslrt_audit"
            / "pilot_catalog.json"
        )
        if not catalog_path.is_file():
            self._catalog_data = None
            return

        data = json.loads(catalog_path.read_text(encoding="utf-8"))
        self._catalog_data = data
        for item in data.get("items", []):
            clip_id = item.get("clip_id")
            phrase = item.get("phrase", "")
            if clip_id:
                self._items_by_clip_id[clip_id] = item
            norm_phrase = normalize_lookup_key(phrase)
            if norm_phrase:
                self._items_by_phrase[norm_phrase] = item
            for alias in item.get("aliases", []) or []:
                norm_alias = normalize_lookup_key(str(alias))
                if norm_alias and norm_alias not in self._items_by_phrase:
                    self._items_by_alias[norm_alias] = item

    @property
    def is_available(self) -> bool:
        self._ensure_loaded()
        return bool(self._catalog_data and self._items_by_clip_id and self.dataset_root_path is not None)

    @property
    def dataset_root_path(self) -> Optional[Path]:
        raw = self.settings.dataset_root.strip()
        if not raw:
            return None
        path = Path(raw).expanduser().resolve()
        return path if path.is_dir() else None

    def list_phrases(self) -> Dict[str, Any]:
        self._ensure_loaded()
        if not self._catalog_data:
            return {
                "catalog_scope": "local_review_view",
                "available": False,
                "total_phrases": 0,
                "exclusions_count": 0,
                "phrases": [],
            }

        phrases: List[Dict[str, Any]] = []
        for item in self._catalog_data.get("items", []):
            phrases.append(
                {
                    "phrase_id": item["phrase_id"],
                    "clip_id": item["clip_id"],
                    "phrase": item["phrase"],
                    "gloss": item.get("gloss"),
                    "aliases": item.get("aliases", []),
                    "source_type": item.get("source_type", "human_dataset_reference"),
                    "review_state": item.get("review_state", "awaiting_isl_review"),
                    "review_label": item.get("review_label", "Dataset example · awaiting ISL review"),
                    "reviewed_by": item.get("reviewed_by"),
                    "media_url": f"/api/v1/media/reference/{item['clip_id']}",
                    "fps": item.get("fps"),
                    "width": item.get("width"),
                    "height": item.get("height"),
                    "duration_sec": item.get("duration_sec"),
                }
            )

        return {
            "catalog_scope": self._catalog_data.get("catalog_scope", "local_review_view"),
            "available": self.dataset_root_path is not None,
            "total_phrases": len(phrases),
            "exclusions_count": self._catalog_data.get("exclusions_count", 0),
            "phrases": phrases,
        }

    def lookup_phrase(self, text: str) -> PhraseLookupResult:
        self._ensure_loaded()
        key = normalize_lookup_key(text)
        if not key:
            return PhraseLookupResult(matched=False, match_type="unmatched")
        if key in self._items_by_phrase:
            return PhraseLookupResult(matched=True, match_type="exact_phrase", item=self._items_by_phrase[key])
        if key in self._items_by_alias:
            return PhraseLookupResult(matched=True, match_type="explicit_alias", item=self._items_by_alias[key])
        return PhraseLookupResult(matched=False, match_type="unmatched")

    def resolve_media_path(self, clip_id: str) -> Tuple[Dict[str, Any], Path]:
        self._ensure_loaded()
        if not _CLIP_ID_RE.match(clip_id):
            raise MediaLookupError(400, "invalid_clip_id", "Clip ID must be a valid opaque identifier.")

        item = self._items_by_clip_id.get(clip_id)
        if not item:
            raise MediaLookupError(404, "clip_not_found", f"Reference clip '{clip_id}' is not in the pilot catalog.")

        root = self.dataset_root_path
        if root is None:
            raise MediaLookupError(
                503,
                "dataset_root_unavailable",
                "SIGNADAPT_DATASET_ROOT is not configured or does not exist on the server.",
            )

        rel_path = item.get("source_relative_path", "")
        candidate = (root / rel_path).resolve()
        if not candidate.is_relative_to(root):
            raise MediaLookupError(403, "forbidden_media_path", "Resolved media path is outside dataset root.")
        if not candidate.is_file():
            raise MediaLookupError(404, "media_file_missing", f"Reference media file for '{clip_id}' is missing on disk.")

        return item, candidate


def get_catalog_service(settings: Settings) -> PilotCatalogService:
    return PilotCatalogService(settings=settings)
