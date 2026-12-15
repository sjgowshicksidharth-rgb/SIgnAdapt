import re
from pathlib import Path
from typing import Iterator, Optional, Tuple

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.config import Settings, get_settings
from app.schemas.common import ErrorDetail, ErrorResponse
from app.services.catalog_service import MediaLookupError, get_catalog_service

router = APIRouter(prefix="/api/v1/media", tags=["Media"])

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK_SIZE = 64 * 1024


def _parse_range_header(range_header: str, file_size: int) -> Optional[Tuple[int, int]]:
    match = _RANGE_RE.match(range_header.strip())
    if not match:
        return None
    start_str, end_str = match.groups()
    if not start_str and not end_str:
        return None

    if start_str and not end_str:
        start = int(start_str)
        end = file_size - 1
    elif not start_str and end_str:
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_str)
        end = min(int(end_str), file_size - 1)

    if start < 0 or start > end or start >= file_size:
        return None
    return start, end


def _iter_file_range(file_path: Path, start: int, length: int) -> Iterator[bytes]:
    with file_path.open("rb") as fh:
        fh.seek(start)
        remaining = length
        while remaining > 0:
            chunk = fh.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.get("/reference/{clip_id}")
def stream_reference_video(
    clip_id: str,
    range_header: Optional[str] = Header(default=None, alias="Range"),
    settings: Settings = Depends(get_settings),
):
    """Stream an allowed pilot reference video by opaque clip_id with HTTP byte-range support."""
    catalog = get_catalog_service(settings)
    try:
        _item, media_path = catalog.resolve_media_path(clip_id)
    except MediaLookupError as exc:
        payload = ErrorResponse(
            error=ErrorDetail(code=exc.code, message=exc.message),
            detail=exc.message,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    file_size = media_path.stat().st_size
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
    }

    if range_header:
        parsed = _parse_range_header(range_header, file_size)
        if parsed is None:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", **base_headers},
            )
        start, end = parsed
        content_length = end - start + 1
        headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_length),
        }
        return StreamingResponse(
            _iter_file_range(media_path, start, content_length),
            status_code=206,
            media_type="video/mp4",
            headers=headers,
        )

    headers = {
        **base_headers,
        "Content-Length": str(file_size),
    }
    return StreamingResponse(
        _iter_file_range(media_path, 0, file_size),
        status_code=200,
        media_type="video/mp4",
        headers=headers,
    )
