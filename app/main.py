"""FastAPI application factory for UCR Workshop Real-time Q&A Platform."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app.apis.combined import router as combined_router
from app.apis.pages import FRONTEND_DIR, router as pages_router
from app.apis.export import router as export_router
from app.apis.participants import router as participants_router
from app.apis.sessions import router as sessions_router
from app.apis.ws import router as ws_router
from app.config import Settings, load_settings
from app.database.db import init_db
from app.realtime.manager import ConnectionManager


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings if settings is not None else load_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        conn = init_db(resolved_settings.db_path)
        conn.close()
        yield

    app = FastAPI(title="UCR Workshop Real-time Q&A Platform", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.ws_manager = ConnectionManager()
    app.include_router(sessions_router)
    app.include_router(export_router)
    app.include_router(combined_router)
    app.include_router(participants_router)
    app.include_router(ws_router)
    app.include_router(pages_router)

    @app.middleware("http")
    async def revalidate_pages(request: Request, call_next):
        """Make browsers check for a newer page, script or stylesheet on every load (cheap 304s)."""
        response = await call_next(request)
        if not request.url.path.startswith("/api/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/health", tags=["system"])
    def health_check() -> dict[str, str]:
        """Lightweight liveness probe for Docker and EC2 monitoring."""
        return {"status": "ok"}

    if FRONTEND_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="assets")

    if resolved_settings.static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(resolved_settings.static_dir)), name="static")

    return app
