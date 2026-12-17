import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import soundfile as sf

from app.core.config import Settings
from app.services.translation_provider import SUPPORTED_LANGUAGES, base_language_code


WHISPER_LANGUAGE_NAMES: Dict[str, str] = {
    "en": "english",
    "ta": "tamil",
    "te": "telugu",
    "kn": "kannada",
    "ml": "malayalam",
    "hi": "hindi",
}


class ASRError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def decode_and_validate_audio(
    audio_path: Path,
    min_duration_sec: float = 0.25,
    max_duration_sec: float = 30.0,
    silence_rms_threshold: float = 0.002,
) -> Dict[str, Any]:
    """Decode audio file via libsndfile, resample to 16kHz mono float32, and check duration/silence."""
    try:
        samples, sr = sf.read(str(audio_path), dtype="float32", always_2d=True)
    except Exception as exc:
        raise ASRError(
            422,
            "invalid_or_unsupported_audio",
            f"Could not decode audio file (supported containers: WAV, FLAC, OGG): {exc}",
        ) from exc

    if samples.size == 0 or sr <= 0:
        raise ASRError(422, "empty_audio_stream", "Decoded audio contains 0 samples.")

    mono = samples.mean(axis=1).astype(np.float32)
    duration_sec = round(float(len(mono) / sr), 3)

    if duration_sec < min_duration_sec:
        raise ASRError(
            422,
            "audio_too_short",
            f"Audio duration ({duration_sec:.2f}s) is shorter than minimum {min_duration_sec:.2f}s.",
        )
    if duration_sec > max_duration_sec:
        raise ASRError(
            422,
            "audio_too_long",
            f"Audio duration ({duration_sec:.2f}s) exceeds maximum allowed {max_duration_sec:.1f}s.",
        )

    rms = float(np.sqrt(np.mean(mono ** 2)))
    is_silence = rms < silence_rms_threshold

    if sr != 16000:
        target_len = max(1, int(round(len(mono) * 16000.0 / sr)))
        x_old = np.linspace(0.0, 1.0, num=len(mono), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
        mono_16k = np.interp(x_new, x_old, mono).astype(np.float32)
    else:
        mono_16k = mono

    return {
        "waveform_16k": mono_16k,
        "sample_rate": 16000,
        "original_sample_rate": int(sr),
        "duration_sec": duration_sec,
        "rms_energy": round(rms, 6),
        "is_silence": is_silence,
    }


class LocalWhisperASRProvider:
    """Lazy-loading local Whisper ASR provider (transcribes in the original language, never translates)."""

    def __init__(self, settings: Settings, backend_override: Optional[Any] = None):
        self.settings = settings
        self._backend_override = backend_override
        self._bundle: Optional[Dict[str, Any]] = None

    def _model_dir(self) -> Optional[Path]:
        raw = (self.settings.asr_model_path or "").strip()
        if not raw:
            return None
        p = Path(raw).expanduser().resolve()
        return p if p.is_dir() else None

    def readiness(self) -> Dict[str, Any]:
        if self._backend_override is not None:
            return {
                "status": "ready",
                "available": True,
                "provider": "whisper-adapter-fixture",
                "message": "Local ASR adapter fixture active.",
                "languages": {
                    code: {"code": code, "name": meta["name"], "available": True, "wer_status": "fixture"}
                    for code, meta in SUPPORTED_LANGUAGES.items()
                },
            }

        model_dir = self._model_dir()
        if model_dir is None:
            return {
                "status": "unavailable",
                "available": False,
                "provider": None,
                "message": "Local Whisper ASR checkpoint is not configured (set WHISPER_MODEL_PATH).",
                "languages": {
                    code: {"code": code, "name": meta["name"], "available": False, "wer_status": "untested"}
                    for code, meta in SUPPORTED_LANGUAGES.items()
                },
            }

        return {
            "status": "ready",
            "available": True,
            "provider": f"local-whisper:{model_dir.name}",
            "message": f"Local Whisper checkpoint ready at {model_dir.name} (transcribes in original language).",
            "languages": {
                code: {
                    "code": code,
                    "name": meta["name"],
                    "available": True,
                    "wer_status": "tested" if code == "en" else "untested",
                }
                for code, meta in SUPPORTED_LANGUAGES.items()
            },
        }

    def _ensure_loaded(self) -> Tuple[Any, Any, Any]:
        if self._bundle is not None:
            return self._bundle["processor"], self._bundle["model"], self._bundle["device"]

        model_dir = self._model_dir()
        if model_dir is None:
            raise ASRError(503, "asr_provider_unavailable", "Local Whisper ASR checkpoint is not configured.")

        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor

        device = "cuda" if torch.cuda.is_available() else "cpu"
        processor = WhisperProcessor.from_pretrained(str(model_dir), local_files_only=True)
        model = WhisperForConditionalGeneration.from_pretrained(str(model_dir), local_files_only=True).to(device)
        model.eval()
        self._bundle = {"processor": processor, "model": model, "device": device, "name": model_dir.name}
        return processor, model, device

    def transcribe_file(self, audio_path: Path, language: str = "en") -> Dict[str, Any]:
        t_total_start = time.perf_counter()
        lang_code = base_language_code(language)
        whisper_lang = WHISPER_LANGUAGE_NAMES.get(lang_code, "english")

        status = self.readiness()
        if not status["available"]:
            raise ASRError(503, "asr_provider_unavailable", status["message"])

        decoded = decode_and_validate_audio(
            audio_path=audio_path,
            min_duration_sec=self.settings.min_voice_audio_duration_sec,
            max_duration_sec=self.settings.max_voice_audio_duration_sec,
            silence_rms_threshold=self.settings.voice_silence_rms_threshold,
        )

        if decoded["is_silence"]:
            end_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)
            return {
                "status": "silence_detected",
                "transcript": "",
                "language": lang_code,
                "model_version": status["provider"],
                "duration_sec": decoded["duration_sec"],
                "rms_energy": decoded["rms_energy"],
                "retry_recommended": True,
                "confirmation_required": False,
                "message": "Only silence or very low audio energy detected. Speak clearly and retry.",
                "timing": {"model_inference_ms": 0.0, "end_to_end_ms": end_ms},
            }

        t_model_start = time.perf_counter()
        if self._backend_override is not None:
            transcript = self._backend_override.transcribe(decoded["waveform_16k"], lang_code)
        else:
            import torch

            processor, model, device = self._ensure_loaded()
            inputs = processor(
                decoded["waveform_16k"],
                sampling_rate=16000,
                return_tensors="pt",
            ).to(device)
            forced_decoder_ids = processor.get_decoder_prompt_ids(
                language=whisper_lang,
                task="transcribe",
            )
            with torch.no_grad():
                pred_ids = model.generate(
                    inputs.input_features,
                    forced_decoder_ids=forced_decoder_ids,
                    max_new_tokens=128,
                )
            transcript = processor.batch_decode(pred_ids, skip_special_tokens=True)[0].strip()

        model_ms = round((time.perf_counter() - t_model_start) * 1000.0, 3)
        end_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)

        if not transcript:
            return {
                "status": "empty_transcript",
                "transcript": "",
                "language": lang_code,
                "model_version": status["provider"],
                "duration_sec": decoded["duration_sec"],
                "rms_energy": decoded["rms_energy"],
                "retry_recommended": True,
                "confirmation_required": False,
                "message": "No intelligible speech recognized. Please edit or re-record.",
                "timing": {"model_inference_ms": model_ms, "end_to_end_ms": end_ms},
            }

        return {
            "status": "transcribed",
            "transcript": transcript,
            "language": lang_code,
            "model_version": status["provider"],
            "duration_sec": decoded["duration_sec"],
            "rms_energy": decoded["rms_energy"],
            "retry_recommended": False,
            "confirmation_required": True,
            "message": "Transcript ready in original language. Review/edit and confirm before translation or ISL lookup.",
            "timing": {"model_inference_ms": model_ms, "end_to_end_ms": end_ms},
        }
