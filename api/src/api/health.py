"""Public health endpoint of the API."""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from pymongo.errors import PyMongoError

from api.db import ReadingsRepository, get_readings_repository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["health"])


class HealthOut(BaseModel):
    """State of the API and of its connection to MongoDB."""

    api: Literal["ok"]
    database: Literal["ok", "unavailable"]


@router.get(
    "/health",
    response_model=HealthOut,
    summary="Estado da API e do banco de dados",
    description=(
        "Informa o estado da API e da conexão com o MongoDB. "
        "Responde 200 mesmo com o banco indisponível e não exige autenticação."
    ),
)
def get_health(
    repository: Annotated[ReadingsRepository, Depends(get_readings_repository)],
) -> HealthOut:
    """Report the API state and whether MongoDB answers a ping (bounded by the client timeouts)."""
    try:
        repository.ping()
    except PyMongoError as error:
        logger.warning("Health check: MongoDB unavailable (%s)", type(error).__name__)
        return HealthOut(api="ok", database="unavailable")
    return HealthOut(api="ok", database="ok")
