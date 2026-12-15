from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

from app.core.config import get_settings
from app.schemas.models import ComponentReadiness


SupportedSourceLanguage = Literal["en", "en-IN", "en-US"]
RequestedTextAction = Literal["normalize", "text-to-speech", "text-to-sign", "process"]


class TextProcessRequest(BaseModel):
    text: str = Field(..., description="Bounded English text input.")
    source_language: SupportedSourceLanguage = Field(
        default="en",
        description="Source language code (English variants supported in Phase 3).",
    )
    requested_action: RequestedTextAction = Field(
        default="process",
        description="Requested downstream action.",
    )

    @field_validator("text")
    @classmethod
    def validate_text_bounds(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Text input must be a string.")
        stripped = value.strip()
        if not stripped:
            raise ValueError("Text input cannot be blank or whitespace only.")
        max_len = get_settings().max_text_length
        if len(stripped) > max_len:
            raise ValueError(f"Text input exceeds maximum length of {max_len} characters.")
        return value


class TextProcessResponse(BaseModel):
    request_id: str
    original_text: str
    processed_text: str
    source_language: SupportedSourceLanguage
    requested_action: RequestedTextAction
    auth_mode: Literal["guest", "authenticated"]
    user_sub: Optional[str] = None
    meaning_preserved: bool = True
    tts_status: ComponentReadiness
    avatar_status: ComponentReadiness
    warnings: List[str] = Field(default_factory=list)
    matched_phrase: bool = False
    match_type: Optional[str] = None
    phrase_id: Optional[str] = None
    clip_id: Optional[str] = None
    caption: Optional[str] = None
    gloss: Optional[str] = None
    source_type: Optional[str] = None
    review_state: Optional[str] = None
    review_label: Optional[str] = None
    media_url: Optional[str] = None
