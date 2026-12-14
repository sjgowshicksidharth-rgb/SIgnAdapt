import re


_HORIZONTAL_SPACE_RE = re.compile(r"[ \t]+")


def normalize_english_text(text: str) -> str:
    """
    Normalize English text while strictly preserving:
    - original casing and proper names
    - negation words and contractions (not, n't, no, never, etc.)
    - numbers and quantities
    - meaningful punctuation (?, !, ., ,, ;, :, -, quotes)
    """
    normalized_newlines = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in normalized_newlines.split("\n")]
    return "\n".join(line for line in lines if line != "" or len(lines) == 1).strip()
