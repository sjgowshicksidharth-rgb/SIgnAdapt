import json
import struct
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Set, Tuple
from urllib.parse import unquote

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import Settings
from app.services.catalog_service import get_catalog_service


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_AVATAR_MANIFEST_PATH = REPO_ROOT / "backend" / "data" / "avatar_manifest.json"
DEFAULT_AVATAR_ASSET_ROOT = REPO_ROOT / "frontend" / "public" / "assets"


class AvatarError(Exception):
    def __init__(self, status_code: int, code: str, message: str, extra: Optional[Dict[str, Any]] = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra or {}
        super().__init__(message)


class AvatarClip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    duration_seconds: float = Field(gt=0, le=120)
    transition_seconds: float = Field(default=0, ge=0, le=0)


class AvatarProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    creator: str = Field(min_length=1)
    license: str = Field(min_length=1)
    source: Optional[str] = None
    attribution: Optional[str] = None


class AvatarReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_role: str = Field(min_length=1)
    reviewed_at: str = Field(min_length=1)
    notes: Optional[str] = None


class AvatarPhrase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,79}$")
    meaning: str = Field(min_length=1, max_length=500)
    english_phrases: List[str] = Field(min_length=1)
    avatar_url: str = Field(pattern=r"^/assets/.+\.glb$")
    clips: List[AvatarClip] = Field(min_length=1, max_length=30)
    review_status: Literal["draft", "validated"]
    requires_facial_controls: bool = True
    provenance: AvatarProvenance
    review: Optional[AvatarReview] = None


class AvatarManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    phrases: List[AvatarPhrase] = Field(default_factory=list)


def normalize_phrase(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text or "").split())


def resolve_asset(asset_root: Path, url: str) -> Path:
    if not url.startswith("/assets/") or "\\" in url or "?" in url or "#" in url:
        raise AvatarError(409, "assets_unavailable", "The animation asset path is invalid.")
    relative = unquote(url[len("/assets/"):])
    if (
        not relative
        or "\\" in relative
        or ":" in relative
        or any(part in (".", "..", "") for part in relative.split("/"))
    ):
        raise AvatarError(409, "assets_unavailable", "The animation asset path is invalid.")
    root = asset_root.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".glb" or not path.is_file():
        raise AvatarError(
            409,
            "assets_unavailable",
            "A required animation asset is missing or outside the asset directory.",
        )
    return path


def glb_animation_names(path: Path) -> Set[str]:
    """Validate self-contained glTF 2.0 GLB structure and extract named animation clips."""
    try:
        with path.open("rb") as f:
            magic, version, length = struct.unpack("<4sII", f.read(12))
            if magic != b"glTF" or version != 2 or length != path.stat().st_size:
                raise ValueError("Invalid GLB header")
            chunk_length, chunk_type = struct.unpack("<II", f.read(8))
            if chunk_type != 0x4E4F534A or chunk_length > length - 20 or chunk_length > 16_000_000:
                raise ValueError("Invalid GLB JSON chunk")
            data = json.loads(f.read(chunk_length))
        if data.get("asset", {}).get("version") != "2.0":
            raise ValueError("Unsupported glTF version")
        for record in data.get("buffers", []) + data.get("images", []):
            if "uri" in record and not str(record["uri"]).startswith("data:"):
                raise ValueError("External GLB dependencies are not allowed")
        return {
            anim["name"]
            for anim in data.get("animations", [])
            if isinstance(anim.get("name"), str)
        }
    except (ValueError, KeyError, TypeError, AttributeError, struct.error, OSError) as exc:
        raise AvatarError(
            409,
            "assets_unavailable",
            "The animation asset is not a valid self-contained GLB.",
        ) from exc


class AvatarService:
    """Manifest-driven 3D avatar sequence planner & viewer readiness service."""

    def __init__(
        self,
        settings: Settings,
        manifest_path: Optional[Path] = None,
        asset_root: Optional[Path] = None,
    ):
        self.settings = settings
        self.manifest_path = Path(manifest_path) if manifest_path else DEFAULT_AVATAR_MANIFEST_PATH
        self.asset_root = Path(asset_root) if asset_root else DEFAULT_AVATAR_ASSET_ROOT

    def read_manifest(self) -> AvatarManifest:
        try:
            manifest = AvatarManifest.model_validate_json(self.manifest_path.read_text(encoding="utf-8"))
            ids = [entry.id for entry in manifest.phrases]
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate phrase IDs in avatar manifest")
            seen_phrases: Set[str] = set()
            for entry in manifest.phrases:
                for p in entry.english_phrases:
                    norm = normalize_phrase(p)
                    if not norm or norm in seen_phrases:
                        raise ValueError("Empty or ambiguous phrase mapping in avatar manifest")
                    seen_phrases.add(norm)
            return manifest
        except (OSError, ValidationError, ValueError) as exc:
            raise AvatarError(
                503,
                "avatar_catalog_unavailable",
                "The avatar phrase manifest is missing or invalid.",
            ) from exc

    def _validate_phrase_assets(self, phrase: AvatarPhrase) -> None:
        path = resolve_asset(self.asset_root, phrase.avatar_url)
        names = glb_animation_names(path)
        if any(clip.name not in names for clip in phrase.clips):
            raise AvatarError(
                409,
                "assets_unavailable",
                "A required animation clip is missing from the avatar asset.",
            )

    def available_phrases(self) -> Tuple[List[AvatarPhrase], int]:
        entries = self.read_manifest().phrases
        approved: List[AvatarPhrase] = []
        pending = 0
        for entry in entries:
            if entry.review_status != "validated" or entry.review is None:
                pending += 1
                continue
            try:
                self._validate_phrase_assets(entry)
                approved.append(entry)
            except AvatarError:
                pending += 1
        return approved, pending

    def test_animation_ready(self) -> bool:
        try:
            path = resolve_asset(self.asset_root, "/assets/avatar-test.glb")
            names = glb_animation_names(path)
            return {"arm-check", "finger-check"}.issubset(names)
        except AvatarError:
            return False

    def get_test_plan(self) -> Dict[str, Any]:
        path = resolve_asset(self.asset_root, "/assets/avatar-test.glb")
        if not {"arm-check", "finger-check"}.issubset(glb_animation_names(path)):
            raise AvatarError(
                409,
                "assets_unavailable",
                "The animation test asset is missing its expected clips (arm-check, finger-check).",
            )
        return {
            "id": "motion-test",
            "phrase_id": None,
            "source_text": "",
            "source_language": "en",
            "english_text": "",
            "caption": "Animation test — not ISL",
            "avatar_url": "/assets/avatar-test.glb",
            "clips": [
                {"name": "arm-check", "duration_seconds": 3, "transition_seconds": 0},
                {"name": "finger-check", "duration_seconds": 3, "transition_seconds": 0},
            ],
            "review_status": "animation_test",
            "requires_facial_controls": False,
            "provenance": {
                "creator": "SignAdapt procedural test rig",
                "license": "CC0-1.0",
                "source": "signadapt-avatar procedural test rig",
                "attribution": "CC0-1.0; animation test only, not ISL",
            },
            "review": None,
        }

    def plan_phrase(self, text: str, language: str = "en", phrase_id: Optional[str] = None) -> Dict[str, Any]:
        clean = normalize_phrase(text)
        if not clean:
            raise AvatarError(422, "invalid_input", "Provide text before requesting a 3D avatar plan.")

        manifest = self.read_manifest()
        matched: Optional[AvatarPhrase] = None
        for entry in manifest.phrases:
            if phrase_id and entry.id == phrase_id:
                matched = entry
                break
            if clean in {normalize_phrase(p) for p in entry.english_phrases}:
                matched = entry
                break

        if matched is not None:
            if matched.review_status != "validated" or matched.review is None:
                raise AvatarError(
                    409,
                    "review_required",
                    "This 3D motion draft has not passed ISL-fluent review and cannot be played as signing.",
                )
            self._validate_phrase_assets(matched)
            return {
                "id": matched.id,
                "phrase_id": matched.id,
                "source_text": text,
                "source_language": language,
                "english_text": matched.english_phrases[0],
                "caption": text,
                "avatar_url": matched.avatar_url,
                "clips": [c.model_dump() for c in matched.clips],
                "review_status": "validated",
                "requires_facial_controls": matched.requires_facial_controls,
                "provenance": matched.provenance.model_dump(),
                "review": matched.review.model_dump(),
            }

        # Never map a linguistic phrase to the procedural test animation.
        # Check whether a human reference video exists in the Stage 4B catalog to offer as an alternative.
        has_reference_video = False
        ref_phrase_id: Optional[str] = None
        try:
            catalog = get_catalog_service(self.settings)
            if catalog.is_available:
                ref = catalog.lookup_exact(clean)
                if ref is not None:
                    has_reference_video = True
                    ref_phrase_id = ref.get("phrase_id")
        except Exception:
            has_reference_video = False

        raise AvatarError(
            422,
            "avatar_motion_unavailable",
            (
                "No linguistically reviewed 3D ISL animation exists for this phrase yet. "
                "The supplied ISL-CSLRT corpus provides human reference videos and text annotations, "
                "not ready-made 3D signing clips. Test movements are kept separate and never used for phrases."
            ),
            extra={
                "has_reference_video": has_reference_video,
                "reference_phrase_id": ref_phrase_id,
                "reviewed_phrase_count": 0,
            },
        )

    def readiness(self) -> Dict[str, Any]:
        viewer_ready = self.test_animation_ready()
        try:
            approved, pending = self.available_phrases()
            manifest_ok = True
        except AvatarError:
            approved, pending = [], 0
            manifest_ok = False

        reviewed_count = len(approved)
        if viewer_ready and manifest_ok:
            msg = (
                f"3D WebGL viewer ready (animation test rig available; {reviewed_count} "
                "linguistically approved 3D ISL phrases)."
            )
            status = "ready"
        else:
            msg = "3D avatar viewer asset or manifest is missing."
            status = "unavailable"

        return {
            "status": status,
            "viewer_ready": viewer_ready,
            "manifest_valid": manifest_ok,
            "test_animation_available": viewer_ready,
            "reviewed_phrase_count": reviewed_count,
            "pending_phrase_count": pending,
            "supported_phrase_ids": [p.id for p in approved],
            "provider": "threejs-avatar-viewer",
            "message": msg,
        }
