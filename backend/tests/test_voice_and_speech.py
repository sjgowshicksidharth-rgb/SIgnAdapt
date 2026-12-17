from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from app.api.routes.speech import get_tts_provider_dep
from app.api.routes.voice import get_asr_provider_dep
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.asr_service import LocalWhisperASRProvider
from app.services.tts_service import LocalTTSAdapter


class _MockASRBackend:
    def __init__(self, output_text: str):
        self.output_text = output_text
        self.calls = []

    def transcribe(self, _waveform_16k: np.ndarray, language: str) -> str:
        self.calls.append(language)
        return self.output_text


class _MockTTSBackend:
    def synthesize(self, _text: str, _language: str) -> bytes:
        return b"RIFF\x24\x00\x00\x00WAVEfmt "


def _make_client(asr_override=None, tts_override=None, asr_path: str = ""):
    settings = Settings(asr_model_path=asr_path, tts_model_path="")
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    if asr_override is not None:
        provider = LocalWhisperASRProvider(settings=settings, backend_override=asr_override)
        app.dependency_overrides[get_asr_provider_dep] = lambda: provider
    if tts_override is not None:
        tts_prov = LocalTTSAdapter(settings=settings, backend_override=tts_override)
        app.dependency_overrides[get_tts_provider_dep] = lambda: tts_prov
    return TestClient(app)


def test_voice_unavailable_and_validation_errors(tmp_path: Path):
    # 1. Unavailable ASR weights -> 503
    client_unavail = _make_client(asr_path="")
    res_unavail = client_unavail.post("/api/v1/voice", files={"file": ("a.wav", b"123", "audio/wav")})
    assert res_unavail.status_code == 503
    assert res_unavail.json()["error"]["code"] == "asr_provider_unavailable"

    # 2. With active adapter: unsupported format, empty, damaged, too short, silence
    client = _make_client(asr_override=_MockASRBackend("hello"))

    res_fmt = client.post("/api/v1/voice", files={"file": ("notes.txt", b"abc", "text/plain")})
    assert res_fmt.status_code == 400
    assert res_fmt.json()["error"]["code"] == "unsupported_audio_format"

    res_empty = client.post("/api/v1/voice", files={"file": ("empty.wav", b"", "audio/wav")})
    assert res_empty.status_code == 422
    assert res_empty.json()["error"]["code"] == "empty_audio_file"

    res_bad = client.post("/api/v1/voice", files={"file": ("broken.wav", b"not-wav", "audio/wav")})
    assert res_bad.status_code == 422
    assert res_bad.json()["error"]["code"] == "invalid_or_unsupported_audio"

    # Too short (< 0.25s)
    short_wav = tmp_path / "short.wav"
    sf.write(short_wav, np.ones(1600, dtype=np.float32) * 0.1, 16000)
    with short_wav.open("rb") as fh:
        res_short = client.post("/api/v1/voice", files={"file": ("short.wav", fh, "audio/wav")})
    assert res_short.status_code == 422
    assert res_short.json()["error"]["code"] == "audio_too_short"

    # Silence (1.0s zeros)
    silence_wav = tmp_path / "silence.wav"
    sf.write(silence_wav, np.zeros(16000, dtype=np.float32), 16000)
    with silence_wav.open("rb") as fh:
        res_sil = client.post("/api/v1/voice", files={"file": ("silence.wav", fh, "audio/wav")})
    assert res_sil.status_code == 200
    assert res_sil.json()["status"] == "silence_detected"
    assert res_sil.json()["transcript"] == ""
    assert res_sil.json()["retry_recommended"] is True


def test_voice_preserves_original_language_transcript_and_speech_adapter(tmp_path: Path):
    asr = _MockASRBackend("मेरी मदद करो")
    tts = _MockTTSBackend()
    client = _make_client(asr_override=asr, tts_override=tts)

    # Non-silent 1s tone WAV
    t = np.linspace(0, 1.0, 16000, endpoint=False, dtype=np.float32)
    tone_wav = tmp_path / "hindi_fixture.wav"
    sf.write(tone_wav, 0.2 * np.sin(2 * np.pi * 440.0 * t), 16000)

    with tone_wav.open("rb") as fh:
        res = client.post("/api/v1/voice?language=hi", files={"file": ("hindi_fixture.wav", fh, "audio/wav")})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "transcribed"
    assert data["language"] == "hi"
    assert data["transcript"] == "मेरी मदद करो"
    assert data["confirmation_required"] is True
    assert asr.calls == ["hi"]

    # Local TTS adapter returns audio/wav
    res_tts = client.post("/api/v1/speech", json={"text": "help me", "language": "en"})
    assert res_tts.status_code == 200
    assert res_tts.headers["content-type"].startswith("audio/wav")
    assert res_tts.content.startswith(b"RIFF")
