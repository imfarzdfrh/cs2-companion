from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session as DBSession
from app.api import auth, player, library, webhook, privacy
from app.core.config import settings
from app.models.database import db_session
from app.services.faceit import Faceit

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    app.state.faceit = Faceit(settings.faceit_api_key)
    try:
        yield
    finally:
        app.state.faceit.close()


def create_app():
    app = FastAPI(title="CS2 Companion v2", version="2.0.0", lifespan=lifespan,
                  docs_url=None if settings.environment == "production" else "/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)
    for router in (auth.router, player.router, library.router, webhook.router, privacy.router):
        app.include_router(router, prefix="/api/v2")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        logger.error("Unexpected request failure: %s %s", request.method, request.url.path,
                     exc_info=exc)
        return JSONResponse({"detail": "Unexpected server error"}, status_code=500)

    @app.get("/api/health")
    def health(db: DBSession = Depends(db_session)):
        db.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/api/v2/capabilities")
    def capabilities():
        return {"steamWeb": True, "faceit": bool(settings.faceit_api_key),
                "inventory": "curated-catalog", "nativeLogin": False, "push": False,
                "remoteAccept": False}

    return app


app = create_app()
