"""Readings endpoints of the API."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.db import ReadingsRepository, get_readings_repository
from api.schemas import ErrorOut, ReadingOut, ReadingsQuery

router = APIRouter(
    prefix="/api",
    tags=["readings"],
    responses={503: {"model": ErrorOut, "description": "Banco de dados indisponível"}},
)

Repository = Annotated[ReadingsRepository, Depends(get_readings_repository)]


# Declared before any parameterized route so that "latest" is never read as an identifier.
@router.get(
    "/readings/latest",
    response_model=list[ReadingOut],
    summary="Última leitura de cada sensor",
    description="Retorna a leitura mais recente de cada sensor, ordenada pelo identificador.",
)
def get_latest_readings(repository: Repository) -> list[ReadingOut]:
    """Return the newest reading of each sensor."""
    return [ReadingOut.from_document(document) for document in repository.latest()]


@router.get(
    "/readings",
    response_model=list[ReadingOut],
    summary="Leituras filtradas",
    description=(
        "Retorna leituras da mais recente para a mais antiga, filtradas por sensor e por período "
        "(`from` e `to` inclusivos). O limite padrão é 100 e o máximo é 1000."
    ),
)
def get_readings(
    query: Annotated[ReadingsQuery, Query()],
    repository: Repository,
) -> list[ReadingOut]:
    """Return readings ordered by timestamp, newest first."""
    documents = repository.find(query.sensor, query.from_, query.to, query.limit)
    return [ReadingOut.from_document(document) for document in documents]
