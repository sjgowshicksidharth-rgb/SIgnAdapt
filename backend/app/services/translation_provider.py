import importlib.util
import json
import re
import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import Settings


SUPPORTED_LANGUAGES: Dict[str, Dict[str, str]] = {
    "en": {
        "code": "en",
        "name": "English",
        "native_label": "English",
        "flores_tag": "eng_Latn",
        "speech_locale": "en-IN",
    },
    "ta": {
        "code": "ta",
        "name": "Tamil",
        "native_label": "தமிழ்",
        "flores_tag": "tam_Taml",
        "speech_locale": "ta-IN",
    },
    "te": {
        "code": "te",
        "name": "Telugu",
        "native_label": "తెలుగు",
        "flores_tag": "tel_Telu",
        "speech_locale": "te-IN",
    },
    "kn": {
        "code": "kn",
        "name": "Kannada",
        "native_label": "ಕನ್ನಡ",
        "flores_tag": "kan_Knda",
        "speech_locale": "kn-IN",
    },
    "ml": {
        "code": "ml",
        "name": "Malayalam",
        "native_label": "മലയാളം",
        "flores_tag": "mal_Mlym",
        "speech_locale": "ml-IN",
    },
    "hi": {
        "code": "hi",
        "name": "Hindi",
        "native_label": "हिन्दी",
        "flores_tag": "hin_Deva",
        "speech_locale": "hi-IN",
    },
}

INDICTRANS2_MODELS = {
    "indic-en": {
        "model_id": "ai4bharat/indictrans2-indic-en-dist-200M",
        "license": "MIT",
        "gated": True,
        "setup_command": (
            "Accept gated terms at https://huggingface.co/ai4bharat/indictrans2-indic-en-dist-200M, "
            "run `huggingface-cli login`, and install `transformers` + `IndicTransToolkit`."
        ),
    },
    "en-indic": {
        "model_id": "ai4bharat/indictrans2-en-indic-dist-200M",
        "license": "MIT",
        "gated": True,
        "setup_command": (
            "Accept gated terms at https://huggingface.co/ai4bharat/indictrans2-en-indic-dist-200M, "
            "run `huggingface-cli login`, and install `transformers` + `IndicTransToolkit`."
        ),
    },
}

_MULTI_SPACE_RE = re.compile(r"\s+")
_TRAILING_PUNCT_RE = re.compile(r"[.!?।]+$")


def normalize_multilingual_key(text: str) -> str:
    """Unicode NFC + collapsed whitespace + strip trailing sentence punctuation for exact phrase table lookup."""
    nfc = unicodedata.normalize("NFC", text.strip())
    collapsed = _MULTI_SPACE_RE.sub(" ", nfc).lower()
    return _TRAILING_PUNCT_RE.sub("", collapsed).strip()


def base_language_code(lang: str) -> str:
    code = (lang or "en").strip().lower()
    if code.startswith("en"):
        return "en"
    return code if code in SUPPORTED_LANGUAGES else "en"


@dataclass
class TranslationResult:
    available: bool
    translated_text: Optional[str]
    source_language: str
    target_language: str
    provider: str
    is_machine_generated: bool
    latency_ms: float = 0.0
    error_code: Optional[str] = None
    message: Optional[str] = None


class TranslationProvider(ABC):
    """Abstract interface for local text translation providers."""

    @abstractmethod
    def readiness(self, direction: str) -> Dict[str, Any]:
        """Return truthful readiness metadata for 'indic-en' or 'en-indic'."""

    @abstractmethod
    def translate(self, text: str, source_lang: str, target_lang: str) -> TranslationResult:
        """Translate text locally without silent external network calls."""


class IndicTrans2LocalProvider(TranslationProvider):
    """
    Optional local IndicTrans2 distilled 200M provider.
    Supports lazy loading from locally available weights (never silently sends text to external APIs).
    """

    def __init__(self, settings: Settings, backend_override: Optional[Any] = None):
        self.settings = settings
        self._backend_override = backend_override
        self._loaded: Dict[str, Any] = {}

    def _deps_installed(self) -> bool:
        return (
            importlib.util.find_spec("transformers") is not None
            and importlib.util.find_spec("IndicTransToolkit") is not None
        )

    def _local_model_path(self, direction: str) -> Optional[Path]:
        raw = (
            self.settings.indictrans2_indic_en_path
            if direction == "indic-en"
            else self.settings.indictrans2_en_indic_path
        )
        if not raw or not raw.strip():
            return None
        p = Path(raw.strip()).expanduser().resolve()
        return p if p.is_dir() else None

    def readiness(self, direction: str) -> Dict[str, Any]:
        meta = INDICTRANS2_MODELS[direction]
        if self._backend_override is not None:
            return {
                "direction": direction,
                "model_id": meta["model_id"],
                "license": meta["license"],
                "gated": meta["gated"],
                "status": "ready",
                "available": True,
                "message": "IndicTrans2 adapter override active (test fixture).",
                "setup_command": meta["setup_command"],
            }

        local_dir = self._local_model_path(direction)
        deps_ok = self._deps_installed()

        if local_dir is not None and deps_ok:
            return {
                "direction": direction,
                "model_id": meta["model_id"],
                "license": meta["license"],
                "gated": meta["gated"],
                "status": "ready",
                "available": True,
                "message": f"Local IndicTrans2 weights ready at {local_dir}.",
                "setup_command": meta["setup_command"],
            }

        reasons = []
        if not deps_ok:
            reasons.append("missing transformers/IndicTransToolkit")
        if local_dir is None:
            reasons.append("local weights not configured (gated Hugging Face access required)")

        return {
            "direction": direction,
            "model_id": meta["model_id"],
            "license": meta["license"],
            "gated": meta["gated"],
            "status": "unavailable",
            "available": False,
            "message": f"IndicTrans2 ({direction}) unavailable: {'; '.join(reasons)}.",
            "setup_command": meta["setup_command"],
        }

    def _ensure_loaded(self, direction: str) -> Optional[Any]:
        if self._backend_override is not None:
            return self._backend_override
        if direction in self._loaded:
            return self._loaded[direction]

        local_dir = self._local_model_path(direction)
        if local_dir is None or not self._deps_installed():
            return None

        import torch
        from IndicTransToolkit.processor import IndicProcessor
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        device = "cuda" if torch.cuda.is_available() else "cpu"
        tokenizer = AutoTokenizer.from_pretrained(str(local_dir), trust_remote_code=True, local_files_only=True)
        model = AutoModelForSeq2SeqLM.from_pretrained(
            str(local_dir),
            trust_remote_code=True,
            local_files_only=True,
        ).to(device)
        model.eval()
        ip = IndicProcessor(inference=True)
        bundle = {"tokenizer": tokenizer, "model": model, "ip": ip, "device": device}
        self._loaded[direction] = bundle
        return bundle

    def translate(self, text: str, source_lang: str, target_lang: str) -> TranslationResult:
        src = base_language_code(source_lang)
        tgt = base_language_code(target_lang)
        if src == tgt:
            return TranslationResult(
                available=True,
                translated_text=text,
                source_language=src,
                target_language=tgt,
                provider="identity",
                is_machine_generated=False,
            )

        direction = "indic-en" if tgt == "en" else "en-indic"
        status = self.readiness(direction)
        if not status["available"]:
            return TranslationResult(
                available=False,
                translated_text=None,
                source_language=src,
                target_language=tgt,
                provider=INDICTRANS2_MODELS[direction]["model_id"],
                is_machine_generated=True,
                error_code="translation_provider_unavailable",
                message=status["message"],
            )

        t0 = time.perf_counter()
        src_tag = SUPPORTED_LANGUAGES[src]["flores_tag"]
        tgt_tag = SUPPORTED_LANGUAGES[tgt]["flores_tag"]

        if self._backend_override is not None:
            translated = self._backend_override.translate_sentence(text, src_tag, tgt_tag)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return TranslationResult(
                available=True,
                translated_text=translated,
                source_language=src,
                target_language=tgt,
                provider=f"{INDICTRANS2_MODELS[direction]['model_id']} (adapter)",
                is_machine_generated=True,
                latency_ms=latency_ms,
            )

        bundle = self._ensure_loaded(direction)
        if bundle is None:
            return TranslationResult(
                available=False,
                translated_text=None,
                source_language=src,
                target_language=tgt,
                provider=INDICTRANS2_MODELS[direction]["model_id"],
                is_machine_generated=True,
                error_code="translation_provider_unavailable",
                message=status["message"],
            )

        import torch

        ip = bundle["ip"]
        tokenizer = bundle["tokenizer"]
        model = bundle["model"]
        device = bundle["device"]

        batch = ip.preprocess_batch([text], src_lang=src_tag, tgt_lang=tgt_tag)
        inputs = tokenizer(batch, truncation=True, padding="longest", return_tensors="pt").to(device)
        with torch.no_grad():
            generated = model.generate(**inputs, num_beams=5, max_length=256, use_cache=False)
        decoded = tokenizer.batch_decode(generated, skip_special_tokens=True, clean_up_tokenization_spaces=True)
        out = ip.postprocess_batch(decoded, lang=tgt_tag)[0]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return TranslationResult(
            available=True,
            translated_text=out,
            source_language=src,
            target_language=tgt,
            provider=INDICTRANS2_MODELS[direction]["model_id"],
            is_machine_generated=True,
            latency_ms=latency_ms,
        )


class MultilingualPhraseTable:
    """Local reviewed/unreviewed multilingual phrase table keyed by stable phrase_id."""

    def __init__(self, table_path: Path):
        self.table_path = table_path
        self._by_phrase_id: Dict[str, Dict[str, Any]] = {}
        self._by_lang_key: Dict[str, Dict[str, Dict[str, Any]]] = {lang: {} for lang in SUPPORTED_LANGUAGES}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.table_path.is_file():
            return
        data = json.loads(self.table_path.read_text(encoding="utf-8"))
        for entry in data.get("phrases", []):
            pid = entry["phrase_id"]
            self._by_phrase_id[pid] = entry
            en_text = entry.get("en", "")
            if en_text:
                self._by_lang_key["en"][normalize_multilingual_key(en_text)] = {
                    "phrase_id": pid,
                    "en": en_text,
                    "text": en_text,
                    "review_status": "reviewed",
                    "reviewed_by": "ISL-CSLRT_source",
                }
            for lang, t_obj in (entry.get("translations") or {}).items():
                if lang in self._by_lang_key and t_obj.get("text"):
                    self._by_lang_key[lang][normalize_multilingual_key(t_obj["text"])] = {
                        "phrase_id": pid,
                        "en": en_text,
                        "text": t_obj["text"],
                        "review_status": t_obj.get("review_status", "pending_bilingual_review"),
                        "reviewed_by": t_obj.get("reviewed_by"),
                    }

    def lookup_by_input(self, text: str, lang: str) -> Optional[Dict[str, Any]]:
        self._ensure_loaded()
        code = base_language_code(lang)
        key = normalize_multilingual_key(text)
        return self._by_lang_key.get(code, {}).get(key)

    def get_localized_caption(self, phrase_id: str, target_lang: str) -> Optional[Dict[str, Any]]:
        self._ensure_loaded()
        code = base_language_code(target_lang)
        entry = self._by_phrase_id.get(phrase_id)
        if not entry:
            return None
        if code == "en":
            return {
                "text": entry["en"],
                "review_status": "reviewed",
                "reviewed_by": "ISL-CSLRT_source",
            }
        t_obj = (entry.get("translations") or {}).get(code)
        if not t_obj:
            return None
        return {
            "text": t_obj["text"],
            "review_status": t_obj.get("review_status", "pending_bilingual_review"),
            "reviewed_by": t_obj.get("reviewed_by"),
        }
