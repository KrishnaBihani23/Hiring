import logging
import uuid

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("app.errors")


def _cors_headers(request: Request) -> dict[str, str]:
    """Cross-origin headers for an error response.

    Starlette handles an unhandled exception outside the CORS middleware, so
    without this a 500 reaches the browser with no cross-origin headers and is
    reported as a CORS failure - hiding the real error from the page.
    """
    from app.core.config import get_settings

    origin = request.headers.get("origin")
    if not origin:
        return {}
    allowed = get_settings().cors_origins_list
    if origin not in allowed and "*" not in allowed:
        return {}
    return {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true",
            "Vary": "Origin"}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.warning(
            "http_exception",
            extra={"path": request.url.path, "status_code": exc.status_code, "request_id": request_id},
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"message": exc.detail, "request_id": request_id}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.warning(
            "validation_error",
            extra={"path": request.url.path, "status_code": 422, "request_id": request_id},
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"error": {"message": "Invalid request", "request_id": request_id}},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        logger.error(
            "unhandled_exception",
            extra={"path": request.url.path, "status_code": 500, "request_id": request_id},
            exc_info=exc,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": {"message": "Internal server error", "request_id": request_id}},
            headers=_cors_headers(request),
        )
