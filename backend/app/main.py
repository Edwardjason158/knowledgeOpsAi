"""KnowledgeOps AI - FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import routers
from app.container import Container, build_container
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.logging import get_logger, log, setup_logging

logger = get_logger("api")


def create_app(container: Container | None = None, settings: Settings | None = None) -> FastAPI:
    settings = settings or (container.settings if container else get_settings())
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if container is None:
            app.state.container = build_container(settings)
        log(logger, logging.INFO, "KnowledgeOps AI started", env=settings.app_env,
            llm_configured=settings.llm_configured, qdrant="server" if settings.qdrant_url else "embedded")
        yield

    app = FastAPI(
        title="KnowledgeOps AI", version="1.0.0", lifespan=lifespan,
        description="Enterprise project intelligence: GitHub + Gmail via MCP, RAG on Qdrant, LangGraph agents.",
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
    )
    if container:  # tests build the container up-front
        app.state.container = container

    @app.exception_handler(AppError)
    async def app_error_handler(_: Request, exc: AppError):
        log(logger, logging.WARNING, "request failed", code=exc.code, status=exc.status_code)
        return JSONResponse(exc.to_dict(), status_code=exc.status_code)

    @app.exception_handler(HTTPException)
    async def http_error_handler(_: Request, exc: HTTPException):
        return JSONResponse({"error": {"code": "http_error", "message": str(exc.detail), "details": {}}},
                            status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
        return JSONResponse({"error": {"code": "validation_error", "message": f"Invalid {where}: {first.get('msg', '')}",
                                       "details": {"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}}},
                            status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log(logger, logging.ERROR, "unhandled error", error=type(exc).__name__)
        return JSONResponse({"error": {"code": "internal_error", "message": "Something went wrong on the server.",
                                       "details": {}}}, status_code=500)

    @app.get("/api/health", tags=["Health"])
    async def health(request: Request):
        c: Container = request.app.state.container
        return {"status": "ok", "llm_configured": c.settings.llm_configured, "embedding_model": c.embedder.name,
                "vector_store": c.store.health(), "google_oauth_configured": c.settings.google_configured}

    for r in routers:
        app.include_router(r)
    return app


def get_app() -> FastAPI:  # uvicorn factory entrypoint: `uvicorn app.main:get_app --factory`
    return create_app()
