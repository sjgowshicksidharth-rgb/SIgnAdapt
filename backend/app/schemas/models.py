from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


ReadinessState = Literal["ready", "unavailable", "client_only"]


class ComponentReadiness(BaseModel):
    status: ReadinessState
    available: bool
    provider: Optional[str] = None
    message: str


class ModelsStatusResponse(BaseModel):
    overall_status: str
    text_processing: ComponentReadiness
    reference_catalog: ComponentReadiness
    recognition: ComponentReadiness
    translation: ComponentReadiness
    asr: ComponentReadiness
    tts: ComponentReadiness
    avatar: ComponentReadiness
    supported_languages: List[Dict[str, str]] = Field(default_factory=list)
    translation_directions: Dict[str, Any] = Field(default_factory=dict)
    asr_languages: Dict[str, Any] = Field(default_factory=dict)
    tts_details: Dict[str, Any] = Field(default_factory=dict)
    avatar_details: Dict[str, Any] = Field(default_factory=dict)
    auth0_configured: bool
    checked_at: str
