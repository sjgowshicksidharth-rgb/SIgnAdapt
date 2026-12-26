from functools import lru_cache
from pathlib import Path
from typing import Annotated, List

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


PLACEHOLDER_MARKERS = ("your-tenant", "your-auth0", "placeholder")


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "SignAdapt API"
    app_version: str = "0.3.0"
    app_env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000

    cors_origins: Annotated[List[str], NoDecode] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    max_text_length: int = 2000

    auth0_domain: str = ""
    auth0_audience: str = ""
    auth0_issuer: str = ""
    auth0_algorithms: Annotated[List[str], NoDecode] = ["RS256"]

    dataset_root: str = Field(
        default="",
        validation_alias=AliasChoices("SIGNADAPT_DATASET_ROOT", "DATASET_ROOT"),
    )
    pilot_catalog_path: str = Field(
        default=str(
            Path(__file__).resolve().parents[3]
            / "data"
            / "processed"
            / "isl_cslrt_audit"
            / "pilot_catalog.json"
        )
    )
    sign_model_dir: str = Field(
        default=str(
            Path(__file__).resolve().parents[3]
            / "artifacts"
            / "models"
            / "isl_pilot_v1"
        )
    )
    mediapipe_model_path: str = Field(
        default=str(
            Path(__file__).resolve().parents[3]
            / "artifacts"
            / "models"
            / "mediapipe"
            / "holistic_landmarker.task"
        )
    )
    max_sign_video_bytes: int = 50 * 1024 * 1024
    max_sign_video_duration_sec: float = 20.0
    min_sign_video_duration_sec: float = 0.35
    sign_uncertainty_threshold: float = 0.45
    sign_min_margin: float = 0.10
    sign_min_motion_score: float = 0.015

    multilingual_phrases_path: str = Field(
        default=str(
            Path(__file__).resolve().parents[1]
            / "data"
            / "multilingual_pilot_phrases.json"
        )
    )
    indictrans2_indic_en_path: str = Field(
        default="",
        validation_alias=AliasChoices("INDICTRANS2_INDIC_EN_PATH", "SIGNADAPT_INDICTRANS2_INDIC_EN_PATH"),
    )
    indictrans2_en_indic_path: str = Field(
        default="",
        validation_alias=AliasChoices("INDICTRANS2_EN_INDIC_PATH", "SIGNADAPT_INDICTRANS2_EN_INDIC_PATH"),
    )

    asr_model_path: str = Field(
        default="",
        validation_alias=AliasChoices("WHISPER_MODEL_PATH", "SIGNADAPT_ASR_MODEL_PATH"),
    )
    max_voice_audio_bytes: int = 20 * 1024 * 1024
    max_voice_audio_duration_sec: float = 30.0
    min_voice_audio_duration_sec: float = 0.25
    voice_silence_rms_threshold: float = 0.002

    tts_model_path: str = Field(
        default="",
        validation_alias=AliasChoices("TTS_MODEL_PATH", "SIGNADAPT_TTS_MODEL_PATH"),
    )
    progress_store_path: str = Field(
        default=str(
            Path(__file__).resolve().parents[3]
            / "data"
            / "processed"
            / "user_progress.json"
        ),
        validation_alias=AliasChoices("PROGRESS_STORE_PATH", "SIGNADAPT_PROGRESS_STORE_PATH"),
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("auth0_algorithms", mode="before")
    @classmethod
    def parse_algorithms(cls, value):
        if isinstance(value, str):
            algos = [item.strip().upper() for item in value.split(",") if item.strip()]
        else:
            algos = [str(item).strip().upper() for item in value if str(item).strip()]
        return [alg for alg in algos if alg != "NONE"] or ["RS256"]

    @property
    def is_auth0_configured(self) -> bool:
        domain = self.auth0_domain.strip().lower()
        audience = self.auth0_audience.strip().lower()
        if not domain or not audience:
            return False
        if any(marker in domain for marker in PLACEHOLDER_MARKERS):
            return False
        if any(marker in audience for marker in PLACEHOLDER_MARKERS):
            return False
        return True

    @property
    def resolved_auth0_issuer(self) -> str:
        if self.auth0_issuer.strip():
            issuer = self.auth0_issuer.strip()
            return issuer if issuer.endswith("/") else f"{issuer}/"
        domain = self.auth0_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        return f"https://{domain}/"

    @property
    def jwks_url(self) -> str:
        domain = self.auth0_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        return f"https://{domain}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
