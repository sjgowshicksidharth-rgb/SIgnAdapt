import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class MediaInspectionResult:
    file_size_bytes: int
    sha256: str
    mp4_brand: str
    decodable: bool
    fps: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    frame_count: Optional[int] = None
    duration_sec: Optional[float] = None
    sampled_frame_signature: List[List[int]] = field(default_factory=list)
    decode_error: Optional[str] = None


def stream_sha256(file_path: Path, chunk_size: int = 65536) -> Tuple[str, int]:
    """Stream file bytes to compute SHA-256 and byte length without loading the whole file."""
    hasher = hashlib.sha256()
    total_bytes = 0
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            total_bytes += len(chunk)
    return hasher.hexdigest(), total_bytes


def read_mp4_ftyp_brand(file_path: Path) -> str:
    """Read the ISO Base Media File Format ftyp major brand (e.g. 'mp42', 'isom')."""
    try:
        with file_path.open("rb") as fh:
            header = fh.read(32)
        if len(header) >= 12 and header[4:8] == b"ftyp":
            brand = header[8:12].decode("ascii", errors="replace").strip("\x00 ")
            return brand or "unknown"
    except OSError:
        pass
    return "unknown"


def _compute_sampled_frame_signature(cap, frame_count: int, sample_count: int) -> List[List[int]]:
    """Sample evenly spaced frames, resize to 8x8 grayscale, and return quantized vectors."""
    import cv2

    if frame_count <= 0 or sample_count <= 0:
        return []

    indices = [
        min(frame_count - 1, max(0, int((i + 0.5) * frame_count / sample_count)))
        for i in range(sample_count)
    ]
    signatures: List[List[int]] = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
        # Quantize 0-255 into 0-15 buckets for compact comparison
        signatures.append([int(val // 16) for val in small.flatten()])
    return signatures


def inspect_video_file(
    file_path: Path,
    sample_frames_count: int = 4,
    skip_media_decode: bool = False,
) -> MediaInspectionResult:
    sha256, size_bytes = stream_sha256(file_path)
    mp4_brand = read_mp4_ftyp_brand(file_path)

    if skip_media_decode:
        return MediaInspectionResult(
            file_size_bytes=size_bytes,
            sha256=sha256,
            mp4_brand=mp4_brand,
            decodable=False,
            decode_error="media_decode_skipped",
        )

    try:
        import cv2
    except ImportError as exc:
        return MediaInspectionResult(
            file_size_bytes=size_bytes,
            sha256=sha256,
            mp4_brand=mp4_brand,
            decodable=False,
            decode_error=f"opencv_unavailable: {exc}",
        )

    cap = cv2.VideoCapture(str(file_path))
    if not cap.isOpened():
        cap.release()
        return MediaInspectionResult(
            file_size_bytes=size_bytes,
            sha256=sha256,
            mp4_brand=mp4_brand,
            decodable=False,
            decode_error="video_open_failed",
        )

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

        ok_first, first_frame = cap.read()
        if not ok_first or first_frame is None:
            return MediaInspectionResult(
                file_size_bytes=size_bytes,
                sha256=sha256,
                mp4_brand=mp4_brand,
                decodable=False,
                fps=round(fps, 3) if fps > 0 else None,
                width=width or None,
                height=height or None,
                frame_count=frame_count or None,
                decode_error="first_frame_unreadable",
            )

        duration_sec = round(frame_count / fps, 3) if (fps > 0 and frame_count > 0) else None
        signatures = _compute_sampled_frame_signature(cap, frame_count, sample_frames_count)
        return MediaInspectionResult(
            file_size_bytes=size_bytes,
            sha256=sha256,
            mp4_brand=mp4_brand,
            decodable=True,
            fps=round(fps, 3) if fps > 0 else None,
            width=width or None,
            height=height or None,
            frame_count=frame_count or None,
            duration_sec=duration_sec,
            sampled_frame_signature=signatures,
        )
    finally:
        cap.release()


def frame_signature_mad(sig_a: List[List[int]], sig_b: List[List[int]]) -> Optional[float]:
    """Mean absolute difference (in 0..15 quantized units) between two sampled frame signatures."""
    if not sig_a or not sig_b or len(sig_a) != len(sig_b):
        return None
    total = 0
    count = 0
    for fa, fb in zip(sig_a, sig_b):
        if len(fa) != len(fb):
            return None
        for a, b in zip(fa, fb):
            total += abs(a - b)
            count += 1
    return round(total / count, 3) if count > 0 else None
