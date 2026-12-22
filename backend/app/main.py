from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import auth, briefs, chat, compare, insights, jobs, qa, sources, spaces
from app.core.config import settings
from app.services import health_service
from app.services.openrouter_client import close_openrouter_client
from app.services.queue_service import close_queue


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    yield
    await close_queue()
    await close_openrouter_client()


def create_app() -> FastAPI:
    app = FastAPI(
        title="SourceCast API",
        description="Timestamp-Cited Research Assistant (backend API)",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # ── CORS ──────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,  # Required for cookies (refresh token)
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Routers ───────────────────────────────────────────────────────────────
    API_PREFIX = "/api/v1"
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(spaces.router, prefix=API_PREFIX)
    app.include_router(sources.router, prefix=API_PREFIX)
    app.include_router(jobs.router, prefix=API_PREFIX)
    app.include_router(qa.router, prefix=API_PREFIX)
    app.include_router(chat.router, prefix=API_PREFIX)
    app.include_router(compare.router, prefix=API_PREFIX)
    app.include_router(insights.router, prefix=API_PREFIX)
    app.include_router(briefs.router, prefix=API_PREFIX)

    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        """Liveness: the API process is up. Checks nothing else, so it stays cheap."""
        return {"status": "ok", "version": "0.1.0"}

    @app.get("/health/ready", tags=["health"])
    async def readiness_check() -> JSONResponse:
        """Readiness: Postgres, Redis, Qdrant and the OpenRouter key all work, else 503."""
        checks = await health_service.check_dependencies()
        ready = all(result == "ok" for result in checks.values())
        return JSONResponse(
            status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "ok" if ready else "unavailable", "checks": checks},
        )

    return app


app = create_app()
