from typing import Literal, Optional
from pydantic import BaseModel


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
    auth0_configured: bool
    checked_at: str
