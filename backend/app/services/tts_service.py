import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings
from app.services.translation_provider import SUPPORTED_LANGUAGES, base_language_code


class TTSError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


class LocalTTSAdapter:
    """Local server-side TTS adapter backed by per-language VITS/MMS-TTS checkpoints."""

    def __init__(self, settings: Settings, backend_override: Optional[Any] = None):
        self.settings = settings
        self._backend_override = backend_override
        self._loaded: Dict[str, Tuple[Any, Any]] = {}

    def _model_dir(self) -> Optional[Path]:
        raw = (self.settings.tts_model_path or "").strip()
        if not raw:
            return None
        p = Path(raw).expanduser().resolve()
        return p if p.exists() else None

    def _available_languages(self, model_dir: Path) -> List[str]:
        return [
            code
            for code in SUPPORTED_LANGUAGES
            if (model_dir / code / "config.json").exists()
        ]

    def readiness(self) -> Dict[str, Any]:
        if self._backend_override is not None:
            return {
                "server_available": True,
                "status": "ready",
                "provider": "local-tts-adapter-fixture",
                "message": "Local TTS adapter fixture active.",
                "supported_languages": list(SUPPORTED_LANGUAGES.keys()),
            }

        model_dir = self._model_dir()
        if model_dir is None:
            return {
                "server_available": False,
                "status": "client_only",
                "provider": "browser-speechSynthesis",
                "message": (
                    "Server-side TTS is not configured (set TTS_MODEL_PATH); "
                    "browser speechSynthesis is used only when a matching language voice exists."
                ),
                "supported_languages": [],
            }

        available_langs = self._available_languages(model_dir)
        if not available_langs:
            return {
                "server_available": False,
                "status": "unavailable",
                "provider": None,
                "message": f"No valid per-language TTS checkpoints found under {model_dir.name}.",
                "supported_languages": [],
            }

        return {
            "server_available": True,
            "status": "ready",
            "provider": f"local-mms-tts:{model_dir.name}",
            "message": f"Local MMS-TTS ready for {', '.join(available_langs)}.",
            "supported_languages": available_langs,
        }

    def _ensure_loaded(self, lang: str) -> Tuple[Any, Any]:
        if lang in self._loaded:
            return self._loaded[lang]

        model_dir = self._model_dir()
        if model_dir is None:
            raise TTSError(
                503,
                "tts_provider_unavailable",
                "Server-side TTS provider is not configured.",
            )

        lang_dir = model_dir / lang
        if not (lang_dir / "config.json").exists():
            raise TTSError(
                503,
                "tts_language_unavailable",
                f"Local TTS checkpoint for language '{lang}' is not available.",
            )

        from transformers import AutoTokenizer, VitsModel

        tokenizer = AutoTokenizer.from_pretrained(str(lang_dir), local_files_only=True)
        model = VitsModel.from_pretrained(
            str(lang_dir),
            local_files_only=True,
            low_cpu_mem_usage=False,
        )
        model.eval()
        self._loaded[lang] = (tokenizer, model)
        return tokenizer, model

    def synthesize(self, text: str, language: str = "en") -> bytes:
        lang = base_language_code(language)
        if self._backend_override is not None:
            return self._backend_override.synthesize(text, lang)

        clean_text = (text or "").strip()
        if not clean_text:
            raise TTSError(422, "tts_empty_text", "Cannot synthesize empty text.")

        tokenizer, model = self._ensure_loaded(lang)

        import numpy as np
        import soundfile as sf
        import torch

        inputs = tokenizer(clean_text, return_tensors="pt")
        with torch.no_grad():
            output = model(**inputs).waveform
        waveform = output[0].detach().cpu().numpy().astype(np.float32)
        sampling_rate = int(getattr(model.config, "sampling_rate", 16000))

        buf = io.BytesIO()
        sf.write(buf, waveform, sampling_rate, format="WAV", subtype="PCM_16")
        return buf.getvalue()
