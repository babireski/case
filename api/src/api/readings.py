"""Readings endpoints of the API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.authentication import get_current_user
from api.db import ReadingsRepository, get_readings_repository
from api.schemas import AggregatePoint, AggregateQuery, ErrorOut, ReadingOut, ReadingsQuery

router = APIRouter(
    prefix="/api",
    tags=["readings"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorOut, "description": "Token ausente ou inválido"},
        503: {"model": ErrorOut, "description": "Banco de dados indisponível"},
    },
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
    "/readings/aggregate",
    response_model=list[AggregatePoint],
    summary="Média por minuto",
    description=(
        "Retorna a média por minuto de um sensor numérico (S01, S02, S05, S07, S08, S09, S10), "
        "em ordem cronológica. `from` e `to` são inclusivos. Sem `from` e `to`, usa os últimos "
        "`limit` minutos. `limit` é o número máximo de minutos (padrão 60, máximo 1440)."
    ),
)
def get_aggregate(
    query: Annotated[AggregateQuery, Query()],
    repository: Repository,
) -> list[AggregatePoint]:
    """Return the per-minute average of a numeric sensor, oldest first."""
    start, end = query.from_, query.to
    if start is None and end is None:
        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=query.limit)
    documents = repository.aggregate(query.sensor, start, end, query.limit)
    return [AggregatePoint.from_document(document) for document in documents]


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
