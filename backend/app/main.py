from __future__ import annotations

import logging
import re
import threading
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.internal import internal_router
from app.api.public import browser_router, health_router
from app.config import get_settings
from app.db import get_engine
from app.schemas import ApiErrorResponse
from app.security import AppError
from app.worker import claim_and_run_next_job

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
logger = logging.getLogger(__name__)

_HTTP_STATUS_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    429: "RATE_LIMITED",
    501: "NOT_IMPLEMENTED",
    503: "SERVICE_UNAVAILABLE",
}


def _get_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing
    incoming = request.headers.get("X-Request-ID", "").strip()
    req_id = incoming if _SAFE_REQUEST_ID_RE.match(incoming) else str(uuid.uuid4())
    request.state.request_id = req_id
    return req_id


def _error_response(request: Request, status_code: int, code: str, message: str) -> JSONResponse:
    req_id = _get_request_id(request)
    payload = ApiErrorResponse(code=code, message=message, requestId=req_id)
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(),
        headers={"X-Request-ID": req_id},
    )


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    stop_event = threading.Event()
    worker_thread: threading.Thread | None = None

    if settings.worker_enabled:

        def _poll_loop() -> None:
            while not stop_event.is_set():
                try:
                    claim_and_run_next_job(get_engine())
                except Exception:
                    logger.warning("Worker tick encountered error; retrying later.")
                stop_event.wait(max(settings.worker_poll_seconds, 0.5))

        worker_thread = threading.Thread(
            target=_poll_loop,
            name="btmaillens-job-worker",
            daemon=True,
        )
        worker_thread.start()

    try:
        yield
    finally:
        stop_event.set()
        if worker_thread is not None:
            worker_thread.join(timeout=2.0)


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title="BTMailLens AI API",
        version=settings.app_version,
        lifespan=_lifespan,
    )

    @application.middleware("http")
    async def request_id_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = _get_request_id(request)
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response

    @application.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _error_response(request, exc.status_code, exc.code, exc.message)

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        _exc: RequestValidationError,
    ) -> JSONResponse:
        return _error_response(request, 400, "VALIDATION_ERROR", "Invalid request payload.")

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        code = _HTTP_STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
        msg = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _error_response(request, exc.status_code, code, msg)

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
        return _error_response(request, 500, "INTERNAL_ERROR", "An unexpected error occurred.")

    application.include_router(health_router)
    application.include_router(internal_router)
    application.include_router(browser_router)
    return application


app = create_app()
