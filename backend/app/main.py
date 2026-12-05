"""FastAPI entrypoint."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import attachments as attachments_api
from app.api import auth, chat, config, conversations, experiments, keys, metrics
from app.api import providers as providers_api
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.ratelimit import RateLimitMiddleware
from app.core.security import CSRFHeaderMiddleware
from app.db.models import Base
from app.db.session import dispose_engine, get_engine, session_scope
from app.experiments.service import mark_interrupted
from app.services.persistence import seed_metadata

log = get_logger("aimo")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if settings.auto_create_tables:
            async with get_engine().begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        async with session_scope() as s:
            await seed_metadata(s)
        await mark_interrupted()
        yield
        await dispose_engine()

    app = FastAPI(title="AIModelOrchestrator", version="0.1.0", lifespan=lifespan)
    # Added last = outermost: CORS answers preflights first, then the rate limit, then the CSRF check.
    app.add_middleware(CSRFHeaderMiddleware)
    app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,  # explicit origins only; credentials are allowed
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Requested-With"],
    )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        # Log the type only (redacted logger); never return internals to the client.
        log.error("unhandled_error", path=request.url.path, error_type=type(exc).__name__)
        return JSONResponse({"error": "Internal server error"}, status_code=500)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    for r in (auth.router, keys.router, attachments_api.router, providers_api.router, config.router, conversations.router, chat.router, metrics.router,
              experiments.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
