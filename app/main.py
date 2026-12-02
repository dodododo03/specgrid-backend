from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import AppError, AuthenticationError, TooManyRequestsError


async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
    headers: dict[str, str] = {}
    if isinstance(exc, AuthenticationError):
        headers["WWW-Authenticate"] = "Bearer"
    if isinstance(exc, TooManyRequestsError):
        headers["Retry-After"] = str(exc.retry_after_seconds)
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
        headers=headers,
    )


# MariaDB errors that mean "another transaction got there first", not a bug: the client may retry.
_RETRYABLE_DB_ERRORS = {
    1020,  # record changed since last read (innodb_snapshot_isolation)
    1205,  # lock wait timeout
    1213,  # deadlock
}


async def handle_db_operational_error(_: Request, exc: OperationalError) -> JSONResponse:
    code = exc.orig.args[0] if exc.orig is not None and exc.orig.args else None
    if code in _RETRYABLE_DB_ERRORS:
        return JSONResponse(
            status_code=409,
            content={"code": "conflict", "message": "동시에 처리 중인 요청과 충돌했습니다. 다시 시도해 주세요."},
        )
    raise exc  # anything else (DB down, etc.) stays a 500


def _mark_binary_fields(node: object) -> None:
    """OpenAPI 3.1 describes uploads as {"contentMediaType": "application/octet-stream"}, which
    Swagger UI renders as a *text* box for arrays of files. Adding format=binary makes it show
    a file picker again. Only the generated docs change; request handling is unaffected."""
    if isinstance(node, dict):
        if node.get("contentMediaType") == "application/octet-stream":
            node.setdefault("format", "binary")
        for value in node.values():
            _mark_binary_fields(value)
    elif isinstance(node, list):
        for value in node:
            _mark_binary_fields(value)


def _install_openapi_fix(app: FastAPI) -> None:
    original = app.openapi

    def openapi() -> dict:
        if app.openapi_schema is None:
            schema = original()
            _mark_binary_fields(schema)
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


class FrontendFiles(StaticFiles):
    """Static files that the browser must revalidate, so a new deploy never runs stale JS modules."""

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app() -> FastAPI:
    # Production: no Swagger/ReDoc/OpenAPI — the public site must not advertise every endpoint
    # (and an "Execute" button) to anyone who clicks around.
    is_prod = settings.app_env == "production"
    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
        swagger_ui_parameters={
            "tryItOutEnabled": True,       # show Execute directly, no "Try it out" click
            "persistAuthorization": True,  # keep the Authorize token across page reloads
        },
    )

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(OperationalError, handle_db_operational_error)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    _install_openapi_fix(app)

    if settings.app_env != "production":
        # Local storage backend: serve uploaded files directly. In production a CDN/S3
        # (or nginx) serves media and MEDIA_BASE_URL points there instead.
        media_dir = Path(settings.media_root)
        media_dir.mkdir(parents=True, exist_ok=True)
        app.mount("/media", StaticFiles(directory=media_dir), name="media")

    # The web frontend (plain HTML/CSS/JS, no build step) is served from the same origin, so it
    # needs no CORS and the WebSocket uses the same host. Mounted last: API routes win.
    if FRONTEND_DIR.is_dir():
        app.mount("/", FrontendFiles(directory=FRONTEND_DIR, html=True), name="frontend")

    return app


app = create_app()
