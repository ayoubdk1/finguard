from __future__ import annotations

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


def _status_title(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "HTTP Error"


def _build_problem_payload(
    *,
    request: Request,
    status_code: int,
    problem_type: str,
    title: str,
    detail: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": problem_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": str(request.url.path),
    }
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        payload["request_id"] = str(request_id)
    return payload


def register_problem_details_handlers(app: FastAPI) -> None:
    async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        if not isinstance(exc, StarletteHTTPException):
            raise exc
        payload = _build_problem_payload(
            request=request,
            status_code=exc.status_code,
            problem_type=f"https://finguard.local/problems/http-{exc.status_code}",
            title=_status_title(exc.status_code),
            detail=exc.detail,
        )
        headers = dict(exc.headers) if exc.headers else {}
        if request.url.path.startswith("/v1/"):
            headers.setdefault("X-API-Version", "v1")
        return JSONResponse(
            status_code=exc.status_code,
            content=payload,
            headers=headers or None,
            media_type="application/problem+json",
        )

    async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        if not isinstance(exc, RequestValidationError):
            raise exc
        payload = _build_problem_payload(
            request=request,
            status_code=422,
            problem_type="https://finguard.local/problems/validation-error",
            title=_status_title(422),
            detail=jsonable_encoder(exc.errors()),
        )
        headers = {"X-API-Version": "v1"} if request.url.path.startswith("/v1/") else None
        return JSONResponse(
            status_code=422,
            content=payload,
            headers=headers,
            media_type="application/problem+json",
        )

    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
