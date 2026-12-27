import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import ai, analyses, architecture, code, graph, insight, repositories
from app.api.deps import Db
from app.config import get_settings
from app.errors import AppError

log = logging.getLogger("codeintel.api")
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="CODEREVEAL", version="0.1.0")
# Stops other websites from reaching this local API through DNS rebinding.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=get_settings().allowed_hosts)


def _error(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


@app.exception_handler(AppError)
def handle_app_error(_: Request, error: AppError) -> JSONResponse:
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after else None
    return _error(error.status, error.code, error.message, headers)


@app.exception_handler(RequestValidationError)
def handle_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    first = error.errors()[0]
    field = ".".join(str(part) for part in first["loc"][1:])
    return _error(422, "invalid_request", f"{field}: {first['msg']}" if field else first["msg"])


@app.exception_handler(HTTPException)
def handle_http_error(_: Request, error: HTTPException) -> JSONResponse:
    return _error(error.status_code, "http_error", str(error.detail))


@app.exception_handler(Exception)
def handle_unexpected(_: Request, error: Exception) -> JSONResponse:
    log.error("unhandled error", exc_info=error)
    return _error(500, "internal_error", "Something went wrong on the server.")


@app.get("/api/v1/health", tags=["health"])
def health(db: Db) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


app.include_router(repositories.router, prefix="/api/v1")
app.include_router(analyses.router, prefix="/api/v1")
app.include_router(code.router, prefix="/api/v1")
app.include_router(graph.router, prefix="/api/v1")
app.include_router(architecture.router, prefix="/api/v1")
app.include_router(insight.router, prefix="/api/v1")
app.include_router(ai.router, prefix="/api/v1")
