import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


AUDIT_SCHEMA_VERSION = "1.0.0"

PROVENANCE_INFO = {
    "dataset_name": "ISL-CSLRT: Indian Sign Language Dataset for Continuous Sign Language Recognition and Translation",
    "authors": "Elakkiya R and Natarajan B",
    "repository": "Mendeley Data V1",
    "doi": "10.17632/kcmpdxky7p.1",
    "license": "CC BY 4.0",
    "reference_url": "https://data.mendeley.com/datasets/kcmpdxky7p/1",
    "publication_claims": {
        "videos": 700,
        "sentences": 100,
        "signers": 7,
        "sentence_frames": 18863,
        "word_images": 1036,
    },
}

IGNORED_FILENAMES = {"thumbs.db"}
VIDEO_EXTENSIONS = {".mp4"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


@dataclass(frozen=True)
class AuditConfig:
    dataset_root: Path
    output_dir: Path
    schema_version: str = AUDIT_SCHEMA_VERSION
    sample_frames_count: int = 4
    skip_media_decode: bool = False

    @classmethod
    def from_env(
        cls,
        dataset_root: Optional[str] = None,
        output_dir: Optional[str] = None,
        skip_media_decode: bool = False,
    ) -> "AuditConfig":
        raw_root = dataset_root or os.environ.get("SIGNADAPT_DATASET_ROOT", "").strip()
        if not raw_root:
            raise ValueError(
                "SIGNADAPT_DATASET_ROOT is not set and --dataset-root was not provided. "
                "Set SIGNADAPT_DATASET_ROOT to the read-only ISL_CSLRT_Corpus directory."
            )
        root_path = Path(raw_root).expanduser().resolve()

        repo_root = Path(__file__).resolve().parents[2]
        default_out = repo_root / "data" / "processed" / "isl_cslrt_audit"
        out_path = Path(output_dir).expanduser().resolve() if output_dir else default_out

        return cls(
            dataset_root=root_path,
            output_dir=out_path,
            skip_media_decode=skip_media_decode,
        )
