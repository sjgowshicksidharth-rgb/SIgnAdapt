import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.routes.text import get_translation_provider_dep
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.translation_provider import IndicTrans2LocalProvider, SUPPORTED_LANGUAGES


REPO_ROOT = Path(__file__).resolve().parents[2]
PILOT_CATALOG = REPO_ROOT / "data" / "processed" / "isl_cslrt_audit" / "pilot_catalog.json"
CORPUS_ROOT = Path(r"C:\Users\sjgow\Desktop\SIgnAdapt-Minor project\ISL_CSLRT_Corpus\ISL_CSLRT_Corpus")


class _MockIndicTransAdapter:
    def __init__(self):
        self.calls = []

    def translate_sentence(self, text: str, src_tag: str, tgt_tag: str) -> str:
        self.calls.append((text, src_tag, tgt_tag))
        return f"[{src_tag}->{tgt_tag}] {text}"


def _make_client(tmp_path: Path, adapter=None, reviewed_table: bool = False):
    dataset_root = tmp_path / "dataset"
    rel_path = "Videos_Sentence_Level/help me/help me (1).MP4"
    media_file = dataset_root / rel_path
    media_file.parent.mkdir(parents=True, exist_ok=True)
    media_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0123456789" * 50)

    catalog_path = tmp_path / "pilot_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "items": [
                    {
                        "phrase_id": "phrase_375d8089619e",
                        "clip_id": "clip_096a7db79a80",
                        "phrase": "help me",
                        "raw_label": "help me",
                        "gloss": "HELP ME",
                        "aliases": [],
                        "source_relative_path": rel_path,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    table_path = REPO_ROOT / "backend" / "app" / "data" / "multilingual_pilot_phrases.json"
    if reviewed_table:
        raw_table = json.loads(table_path.read_text(encoding="utf-8"))
        for p in raw_table["phrases"]:
            for t in p["translations"].values():
                t["review_status"] = "reviewed"
                t["reviewed_by"] = "test_bilingual_reviewer"
        custom_table = tmp_path / "reviewed_table.json"
        custom_table.write_text(json.dumps(raw_table, ensure_ascii=False), encoding="utf-8")
        table_path = custom_table

    settings = Settings(
        dataset_root=str(dataset_root),
        pilot_catalog_path=str(catalog_path),
        multilingual_phrases_path=str(table_path),
        indictrans2_indic_en_path="",
        indictrans2_en_indic_path="",
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    if adapter is not None:
        provider = IndicTrans2LocalProvider(settings=settings, backend_override=adapter)
        app.dependency_overrides[get_translation_provider_dep] = lambda: provider
    return TestClient(app)


def test_models_status_reports_five_languages_and_offline_indictrans2(tmp_path: Path):
    client = _make_client(tmp_path)
    res = client.get("/api/v1/models/status")
    assert res.status_code == 200
    data = res.json()

    codes = {lang["code"] for lang in data["supported_languages"]}
    assert codes == {"en", "ta", "te", "kn", "ml", "hi"}
    assert data["translation"]["available"] is False
    assert data["translation_directions"]["indic-en"]["available"] is False
    assert data["translation_directions"]["en-indic"]["available"] is False
    assert "huggingface.co/ai4bharat/indictrans2-indic-en-dist-200M" in (
        data["translation_directions"]["indic-en"]["setup_command"]
    )


def test_all_five_languages_both_directions_with_offline_mt_and_confirmation(tmp_path: Path):
    client = _make_client(tmp_path)
    samples = {
        "ta": "எனக்கு உதவுங்கள்",
        "te": "నాకు సహాయం చేయండి",
        "kn": "ನನಗೆ ಸಹಾಯ ಮಾಡಿ",
        "ml": "എന്നെ സഹായിക്കൂ",
        "hi": "मेरी मदद करो",
    }

    for lang, phrase_text in samples.items():
        # 1. Regional -> ISL without confirmation: must ask user to confirm English meaning
        res1 = client.post(
            "/api/v1/text",
            json={
                "text": phrase_text,
                "source_language": lang,
                "requested_action": "text-to-sign",
            },
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["original_text"] == phrase_text
        assert d1["english_intermediate"] == "help me"
        assert d1["review_status"] == "pending_bilingual_review"
        assert d1["confirmation_required"] is True
        assert d1["matched_phrase"] is False
        assert d1["media_url"] is None

        # 2. Regional -> ISL after explicit user confirmation
        res2 = client.post(
            "/api/v1/text",
            json={
                "text": phrase_text,
                "source_language": lang,
                "requested_action": "text-to-sign",
                "confirmed_english": d1["english_intermediate"],
            },
        )
        assert res2.status_code == 200
        d2 = res2.json()
        assert d2["matched_phrase"] is True
        assert d2["phrase_id"] == "phrase_375d8089619e"
        assert d2["media_url"] == "/api/v1/media/reference/clip_096a7db79a80"

        # 3. English -> Regional (offline IndicTrans2 falls back to unreviewed seed clearly labelled)
        res3 = client.post(
            "/api/v1/text",
            json={
                "text": "help me",
                "source_language": "en",
                "target_language": lang,
                "requested_action": "text-to-speech",
            },
        )
        assert res3.status_code == 200
        d3 = res3.json()
        assert d3["translated_output"] == phrase_text
        assert d3["translation_source"] == "unreviewed_seed"
        assert d3["review_status"] == "pending_bilingual_review"


def test_negatives_numbers_questions_blank_and_unsupported_language(tmp_path: Path):
    client = _make_client(tmp_path)

    # Similar negative in Hindi must NOT match "help me"
    neg_res = client.post(
        "/api/v1/text",
        json={
            "text": "मेरी मदद मत करो",
            "source_language": "hi",
            "requested_action": "text-to-sign",
        },
    )
    assert neg_res.status_code == 200
    neg_data = neg_res.json()
    assert neg_data["processed_text"] == "मेरी मदद मत करो"
    assert neg_data["matched_phrase"] is False
    assert neg_data["translation_source"] == "unavailable"

    # Question + number in Tamil preserved
    q_res = client.post(
        "/api/v1/text",
        json={
            "text": "எனக்கு 2 டிக்கெட் தேவையில்லையா?",
            "source_language": "ta",
            "requested_action": "text-to-sign",
        },
    )
    assert q_res.status_code == 200
    assert q_res.json()["processed_text"] == "எனக்கு 2 டிக்கெட் தேவையில்லையா?"
    assert q_res.json()["matched_phrase"] is False

    # Blank text -> 422
    blank_res = client.post(
        "/api/v1/text",
        json={"text": "   ", "source_language": "hi", "requested_action": "text-to-sign"},
    )
    assert blank_res.status_code == 422

    # Unsupported language -> 422
    unsup_res = client.post(
        "/api/v1/text",
        json={"text": "hello", "source_language": "fr", "requested_action": "process"},
    )
    assert unsup_res.status_code == 422


def test_indictrans2_adapter_flores_tags_and_reviewed_table_bypass(tmp_path: Path):
    adapter = _MockIndicTransAdapter()
    client = _make_client(tmp_path, adapter=adapter)

    # Unseen Hindi sentence routed through IndicTrans2 adapter with hin_Deva -> eng_Latn
    res = client.post(
        "/api/v1/text",
        json={
            "text": "मुझे 2 टिकट चाहिए?",
            "source_language": "hi",
            "requested_action": "text-to-sign",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["translation_source"] == "indictrans2_machine"
    assert data["confirmation_required"] is True
    assert data["english_intermediate"] == "[hin_Deva->eng_Latn] मुझे 2 टिकट चाहिए?"
    assert adapter.calls[0] == ("मुझे 2 टिकट चाहिए?", "hin_Deva", "eng_Latn")

    # Reviewed phrase table entry maps directly without confirmation
    reviewed_client = _make_client(tmp_path / "rev", reviewed_table=True)
    rev_res = reviewed_client.post(
        "/api/v1/text",
        json={"text": "मेरी मदद करो", "source_language": "hi", "requested_action": "text-to-sign"},
    )
    assert rev_res.status_code == 200
    rev_data = rev_res.json()
    assert rev_data["translation_source"] == "reviewed_phrase_table"
    assert rev_data["confirmation_required"] is False
    assert rev_data["matched_phrase"] is True
    assert rev_data["media_url"] == "/api/v1/media/reference/clip_096a7db79a80"
