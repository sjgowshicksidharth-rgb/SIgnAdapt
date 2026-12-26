import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.core.config import Settings


AttemptOutcome = Literal[
    "matched_target",
    "different_prediction",
    "uncertain",
    "insufficient_motion",
    "error",
]

MAX_EVENTS_PER_USER = 100


class UserPreferences(BaseModel):
    tts_enabled: bool = True
    prefer_avatar: bool = False
    captions_enabled: bool = True
    reduced_motion: bool = False
    notifications_enabled: bool = True


class AttemptEventInput(BaseModel):
    phrase_id: str = Field(min_length=1, max_length=120)
    phrase_label: str = Field(min_length=1, max_length=300)
    outcome: AttemptOutcome
    predicted_phrase: Optional[str] = Field(default=None, max_length=300)
    is_review_preview: bool = True


class LessonCompletionInput(BaseModel):
    phrase_id: str = Field(min_length=1, max_length=120)
    completed: bool = True


def _empty_user_record() -> Dict[str, Any]:
    return {
        "events": [],
        "completed_lessons": [],
        "preferences": UserPreferences().model_dump(),
        "updated_at": None,
    }


def summarize_user_record(user_sub: str, record: Dict[str, Any]) -> Dict[str, Any]:
    events: List[Dict[str, Any]] = record.get("events", [])
    completed: List[str] = record.get("completed_lessons", [])
    prefs = UserPreferences.model_validate(record.get("preferences") or {}).model_dump()

    counts = {
        "matched_target": 0,
        "different_prediction": 0,
        "uncertain": 0,
        "insufficient_motion": 0,
        "error": 0,
    }
    for evt in events:
        outcome = evt.get("outcome")
        if outcome in counts:
            counts[outcome] += 1

    return {
        "user_scope": "authenticated",
        "account_id_hash": user_sub[-8:] if len(user_sub) >= 8 else user_sub,
        "attempt_count": len(events),
        "target_match_count": counts["matched_target"],
        "different_prediction_count": counts["different_prediction"],
        "uncertain_count": counts["uncertain"],
        "insufficient_motion_count": counts["insufficient_motion"],
        "completed_lessons": completed,
        "completed_lesson_count": len(completed),
        "recent_events": list(reversed(events[-20:])),
        "preferences": prefs,
        "updated_at": record.get("updated_at"),
    }


_store_lock = threading.Lock()


class ProgressService:
    """Stores per-user learning progress & preferences isolated strictly by verified Auth0 sub."""

    def __init__(self, settings: Settings):
        self.store_path = Path(settings.progress_store_path).expanduser().resolve()

    def _read_all(self) -> Dict[str, Any]:
        if not self.store_path.is_file():
            return {"schema_version": 1, "users": {}}
        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("users"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"schema_version": 1, "users": {}}

    def _write_all(self, data: Dict[str, Any]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.store_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(self.store_path)

    def get_progress(self, user_sub: str) -> Dict[str, Any]:
        with _store_lock:
            data = self._read_all()
            record = data["users"].get(user_sub) or _empty_user_record()
            return summarize_user_record(user_sub, record)

    def record_attempt(self, user_sub: str, payload: AttemptEventInput) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        event = {
            "phrase_id": payload.phrase_id,
            "phrase_label": payload.phrase_label,
            "outcome": payload.outcome,
            "predicted_phrase": payload.predicted_phrase,
            "is_review_preview": payload.is_review_preview,
            "timestamp": now_iso,
        }
        with _store_lock:
            data = self._read_all()
            record = data["users"].setdefault(user_sub, _empty_user_record())
            events = record.setdefault("events", [])
            events.append(event)
            if len(events) > MAX_EVENTS_PER_USER:
                record["events"] = events[-MAX_EVENTS_PER_USER:]
            record["updated_at"] = now_iso
            self._write_all(data)
            return summarize_user_record(user_sub, record)

    def set_lesson_completion(self, user_sub: str, payload: LessonCompletionInput) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with _store_lock:
            data = self._read_all()
            record = data["users"].setdefault(user_sub, _empty_user_record())
            completed = set(record.get("completed_lessons", []))
            if payload.completed:
                completed.add(payload.phrase_id)
            else:
                completed.discard(payload.phrase_id)
            record["completed_lessons"] = sorted(completed)
            record["updated_at"] = now_iso
            self._write_all(data)
            return summarize_user_record(user_sub, record)

    def update_preferences(self, user_sub: str, prefs: UserPreferences) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with _store_lock:
            data = self._read_all()
            record = data["users"].setdefault(user_sub, _empty_user_record())
            record["preferences"] = prefs.model_dump()
            record["updated_at"] = now_iso
            self._write_all(data)
            return summarize_user_record(user_sub, record)

    def reset_user_progress(self, user_sub: str) -> Dict[str, Any]:
        with _store_lock:
            data = self._read_all()
            if user_sub in data["users"]:
                existing_prefs = data["users"][user_sub].get("preferences")
                fresh = _empty_user_record()
                if existing_prefs:
                    fresh["preferences"] = UserPreferences.model_validate(existing_prefs).model_dump()
                data["users"][user_sub] = fresh
                self._write_all(data)
            return summarize_user_record(user_sub, data["users"].get(user_sub) or _empty_user_record())
