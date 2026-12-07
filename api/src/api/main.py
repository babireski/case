"""FastAPI application of the telemetry API."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from api.alerts import router as alerts_router
from api.authentication import router as authentication_router
from api.config import get_settings
from api.db import close_client
from api.health import router as health_router
from api.readings import router as readings_router
from api.settings import router as settings_router
from api.stream import router as stream_router

logger = logging.getLogger(__name__)

DATABASE_UNAVAILABLE = "Banco de dados indisponível"
INTERNAL_ERROR = "Erro interno"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start without touching MongoDB and close the client on shutdown."""
    if get_settings().has_weak_secret():
        logger.warning(
            "JWT_SECRET is the development default or shorter than 32 bytes: set a long random value"
        )
    yield
    close_client()


async def database_error_handler(request: Request, error: Exception) -> JSONResponse:
    """Answer 503 when MongoDB fails. The API keeps running and retries on the next request."""
    logger.warning("MongoDB unavailable (%s) on %s", type(error).__name__, request.url.path)
    return JSONResponse(status_code=503, content={"detail": DATABASE_UNAVAILABLE})


async def unexpected_error_handler(request: Request, error: Exception) -> JSONResponse:
    """Answer 500 without exposing the cause to the client."""
    logger.error("Unhandled error on %s", request.url.path, exc_info=error)
    return JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR})


def create_app() -> FastAPI:
    """Build the application with its error handlers."""
    app = FastAPI(
        title="Telemetry API",
        description="Readings, alerts and settings of the factory telemetry dashboard.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(health_router)
    app.include_router(authentication_router)
    app.include_router(readings_router)
    app.include_router(alerts_router)
    app.include_router(stream_router)
    app.include_router(settings_router)
    app.add_exception_handler(PyMongoError, database_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)
    return app


app = create_app()
