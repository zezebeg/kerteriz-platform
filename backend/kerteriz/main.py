"""FastAPI giriş noktası. Çalıştırma: uvicorn kerteriz.main:app --reload"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kerteriz.applications import router as applications_router
from kerteriz.auth import CurrentUser
from kerteriz.config import get_api_settings
from kerteriz.cv import router as cv_router
from kerteriz.deps import close_pool
from kerteriz.documents import router as documents_router
from kerteriz.jobs import router as jobs_router
from kerteriz.llm_tasks import router as llm_tasks_router
from kerteriz.profile import router as profile_router
from kerteriz.queries import router as queries_router
from kerteriz.recommendations import router as recommendations_router
from kerteriz.scans import router as scans_router
from kerteriz.scoring import router as scoring_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_pool()


def create_app() -> FastAPI:
    settings = get_api_settings()
    app = FastAPI(title="Kerteriz API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        # Belge indirmede dosya adını arayüz okuyabilsin
        expose_headers=["Content-Disposition"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "llm_provider": settings.llm_provider.value}

    @app.get("/me")
    def me(user: CurrentUser) -> dict[str, str]:
        # Yalnızca doğrulanmış jetondaki kimlik; istemcinin gönderdiği hiçbir alan kullanılmaz.
        return {"user_id": user["sub"]}

    app.include_router(profile_router)
    app.include_router(cv_router)
    app.include_router(llm_tasks_router)
    app.include_router(scoring_router)
    app.include_router(jobs_router)
    app.include_router(documents_router)
    app.include_router(applications_router)
    app.include_router(scans_router)
    app.include_router(queries_router)
    app.include_router(recommendations_router)

    return app


app = create_app()
