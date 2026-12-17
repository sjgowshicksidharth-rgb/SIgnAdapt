import re
import unicodedata


_HORIZONTAL_SPACE_RE = re.compile(r"[ \t]+")


def normalize_english_text(text: str) -> str:
    """
    Normalize Unicode/English text while strictly preserving:
    - Unicode NFC form for Tamil/Telugu/Kannada/Malayalam/Hindi scripts
    - original casing and proper names
    - negation words and contractions (not, n't, no, never, etc.)
    - numbers and quantities
    - meaningful punctuation (?, !, ., ,, ;, :, -, quotes, ।)
    """
    nfc = unicodedata.normalize("NFC", text)
    normalized_newlines = nfc.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in normalized_newlines.split("\n")]
    return "\n".join(line for line in lines if line != "" or len(lines) == 1).strip()
