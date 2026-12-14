import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import JSONResponse

from app.core.security import AuthUser, get_optional_user
from app.schemas.common import ErrorDetail, ErrorResponse

router = APIRouter(prefix="/api/v1", tags=["Sign"])


@router.post("/sign")
async def recognize_sign(
    file: Optional[UploadFile] = File(default=None),
    user: Optional[AuthUser] = Depends(get_optional_user),
):
    request_id = str(uuid.uuid4())
    message = (
        "ISL sign recognition model is not yet available. "
        "Sign recognition inference is scheduled for a later phase."
    )
    payload = ErrorResponse(
        error=ErrorDetail(
            code="sign_model_unavailable",
            message=message,
            details={
                "component": "recognition",
                "status": "unavailable",
                "filename": file.filename if file else None,
                "auth_mode": "authenticated" if user else "guest",
            },
            request_id=request_id,
        ),
        detail=message,
    )
    return JSONResponse(status_code=503, content=payload.model_dump())
