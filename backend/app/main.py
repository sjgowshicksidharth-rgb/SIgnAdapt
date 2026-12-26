import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import auth, avatar, health, learning, media, models, phrases, progress, sign, speech, text, voice
from app.core.config import get_settings
from app.core.security import AuthError
from app.schemas.common import ErrorDetail, ErrorResponse


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="SignAdapt FastAPI Backend — Phase 3 Text Processing, Model Readiness, and Auth0 Verification",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AuthError)
    async def auth_error_handler(_request: Request, exc: AuthError):
        request_id = str(uuid.uuid4())
        payload = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                request_id=request_id,
            ),
            detail=exc.message,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, exc: RequestValidationError):
        request_id = str(uuid.uuid4())
        errors = exc.errors()
        first_msg = errors[0].get("msg", "Invalid request input.") if errors else "Invalid request input."
        payload = ErrorResponse(
            error=ErrorDetail(
                code="validation_error",
                message=first_msg,
                details=[
                    {
                        "loc": list(err.get("loc", [])),
                        "msg": err.get("msg", ""),
                        "type": err.get("type", ""),
                    }
                    for err in errors
                ],
                request_id=request_id,
            ),
            detail=first_msg,
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        request_id = str(uuid.uuid4())
        msg = exc.detail if isinstance(exc.detail, str) else "HTTP request error."
        payload = ErrorResponse(
            error=ErrorDetail(
                code=f"http_{exc.status_code}",
                message=msg,
                details=exc.detail if not isinstance(exc.detail, str) else None,
                request_id=request_id,
            ),
            detail=msg,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, _exc: Exception):
        request_id = str(uuid.uuid4())
        msg = "An unexpected internal server error occurred."
        payload = ErrorResponse(
            error=ErrorDetail(
                code="internal_server_error",
                message=msg,
                request_id=request_id,
            ),
            detail=msg,
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    app.include_router(health.router)
    app.include_router(models.router)
    app.include_router(phrases.router)
    app.include_router(media.router)
    app.include_router(text.router)
    app.include_router(sign.router)
    app.include_router(voice.router)
    app.include_router(speech.router)
    app.include_router(avatar.router)
    app.include_router(learning.router)
    app.include_router(progress.router)
    app.include_router(auth.router)

    return app


app = create_app()
