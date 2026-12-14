import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import openpyxl


_MULTI_SPACE_RE = re.compile(r"\s+")


def normalize_rel_path(path_str: str) -> str:
    """Convert backslashes to forward slashes and strip leading dataset prefix if present."""
    cleaned = path_str.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.startswith("ISL_CSLRT_Corpus/"):
        cleaned = cleaned[len("ISL_CSLRT_Corpus/") :]
    return cleaned


def make_comparison_key(text: str) -> str:
    """
    Build a comparison key (lowercased, slash-normalized, collapsed whitespace)
    for matching and collision detection, WITHOUT modifying the original string.
    """
    norm = normalize_rel_path(text).lower()
    return _MULTI_SPACE_RE.sub(" ", norm).strip()


def make_label_comparison_key(label: str) -> str:
    """Collapse internal spaces and case-fold a sentence/label for candidate alias checks."""
    return _MULTI_SPACE_RE.sub(" ", label.strip().lower())


@dataclass
class GlossEntry:
    row_number: int
    sentence: str
    gloss: str
    sentence_key: str


@dataclass
class WorkbookVideoRow:
    row_number: int
    sentence: str
    raw_location: str
    rel_path: str
    comparison_key: str


@dataclass
class WorkbookFrameRow:
    row_number: int
    label: str
    raw_location: str
    rel_path: str
    comparison_key: str


@dataclass
class MetadataBundle:
    gloss_entries: List[GlossEntry] = field(default_factory=list)
    video_rows: List[WorkbookVideoRow] = field(default_factory=list)
    sentence_frame_rows: List[WorkbookFrameRow] = field(default_factory=list)
    word_frame_rows: List[WorkbookFrameRow] = field(default_factory=list)
    malformed_rows: List[Dict[str, str]] = field(default_factory=list)
    missing_metadata_files: List[str] = field(default_factory=list)


def load_gloss_csv(csv_path: Path, malformed_rows: List[Dict[str, str]]) -> List[GlossEntry]:
    entries: List[GlossEntry] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header or len(header) < 2:
            malformed_rows.append(
                {
                    "file": csv_path.name,
                    "row": "1",
                    "reason": "Missing or invalid CSV header (expected Sentence, SIGN GLOSSES).",
                }
            )
            return entries

        for row_idx, row in enumerate(reader, start=2):
            if not row or all(not cell.strip() for cell in row):
                continue
            if len(row) != 2:
                malformed_rows.append(
                    {
                        "file": csv_path.name,
                        "row": str(row_idx),
                        "reason": f"Expected 2 columns, found {len(row)}: {row}",
                    }
                )
                continue
            sentence = row[0].strip()
            gloss = row[1].strip()
            if not sentence or not gloss:
                malformed_rows.append(
                    {
                        "file": csv_path.name,
                        "row": str(row_idx),
                        "reason": "Empty sentence or gloss cell.",
                    }
                )
                continue
            entries.append(
                GlossEntry(
                    row_number=row_idx,
                    sentence=sentence,
                    gloss=gloss,
                    sentence_key=make_label_comparison_key(sentence),
                )
            )
    return entries


def _load_two_col_xlsx(
    xlsx_path: Path,
    malformed_rows: List[Dict[str, str]],
) -> List[Tuple[int, str, str]]:
    rows_out: List[Tuple[int, str, str]] = []
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        iterator = ws.iter_rows(values_only=True)
        header = next(iterator, None)
        if not header or len(header) < 2:
            malformed_rows.append(
                {
                    "file": xlsx_path.name,
                    "row": "1",
                    "reason": "Missing or invalid XLSX header (expected 2 columns).",
                }
            )
            return rows_out

        for row_idx, row in enumerate(iterator, start=2):
            if not row or all(cell is None or str(cell).strip() == "" for cell in row):
                continue
            col0 = "" if len(row) < 1 or row[0] is None else str(row[0]).strip()
            col1 = "" if len(row) < 2 or row[1] is None else str(row[1]).strip()
            if not col0 or not col1:
                malformed_rows.append(
                    {
                        "file": xlsx_path.name,
                        "row": str(row_idx),
                        "reason": f"Incomplete row: ({col0!r}, {col1!r})",
                    }
                )
                continue
            rows_out.append((row_idx, col0, col1))
    finally:
        wb.close()
    return rows_out


def load_corpus_metadata(dataset_root: Path) -> MetadataBundle:
    bundle = MetadataBundle()
    csv_dir = dataset_root / "corpus_csv_files"

    gloss_csv = csv_dir / "ISL Corpus sign glosses.csv"
    if gloss_csv.is_file():
        bundle.gloss_entries = load_gloss_csv(gloss_csv, bundle.malformed_rows)
    else:
        bundle.missing_metadata_files.append(str(gloss_csv))

    video_xlsx = csv_dir / "ISL_CSLRT_Corpus details.xlsx"
    if video_xlsx.is_file():
        for row_idx, sentence, raw_loc in _load_two_col_xlsx(video_xlsx, bundle.malformed_rows):
            rel = normalize_rel_path(raw_loc)
            bundle.video_rows.append(
                WorkbookVideoRow(
                    row_number=row_idx,
                    sentence=sentence,
                    raw_location=raw_loc,
                    rel_path=rel,
                    comparison_key=make_comparison_key(rel),
                )
            )
    else:
        bundle.missing_metadata_files.append(str(video_xlsx))

    frame_xlsx = csv_dir / "ISL_CSLRT_Corpus_frame_details.xlsx"
    if frame_xlsx.is_file():
        for row_idx, label, raw_loc in _load_two_col_xlsx(frame_xlsx, bundle.malformed_rows):
            rel = normalize_rel_path(raw_loc)
            bundle.sentence_frame_rows.append(
                WorkbookFrameRow(
                    row_number=row_idx,
                    label=label,
                    raw_location=raw_loc,
                    rel_path=rel,
                    comparison_key=make_comparison_key(rel),
                )
            )
    else:
        bundle.missing_metadata_files.append(str(frame_xlsx))

    word_xlsx = csv_dir / "ISL_CSLRT_Corpus_word_details.xlsx"
    if word_xlsx.is_file():
        for row_idx, label, raw_loc in _load_two_col_xlsx(word_xlsx, bundle.malformed_rows):
            rel = normalize_rel_path(raw_loc)
            bundle.word_frame_rows.append(
                WorkbookFrameRow(
                    row_number=row_idx,
                    label=label,
                    raw_location=raw_loc,
                    rel_path=rel,
                    comparison_key=make_comparison_key(rel),
                )
            )
    else:
        bundle.missing_metadata_files.append(str(word_xlsx))

    return bundle
