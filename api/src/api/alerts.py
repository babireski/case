"""Alerts endpoint of the API."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from api.authentication import get_current_user
from api.db import ReadingsRepository, get_readings_repository
from api.schemas import AlertsQuery, ErrorOut, ReadingOut

router = APIRouter(
    prefix="/api",
    tags=["alerts"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorOut, "description": "Token ausente ou inválido"},
        503: {"model": ErrorOut, "description": "Banco de dados indisponível"},
    },
)

Repository = Annotated[ReadingsRepository, Depends(get_readings_repository)]


@router.get(
    "/alerts",
    response_model=list[ReadingOut],
    summary="Alertas",
    description=(
        "Retorna as leituras com nível WARNING ou CRITICAL, da mais recente para a mais antiga, "
        "filtradas por nível e por período (`from` e `to` inclusivos). "
        "O limite padrão é 100 e o máximo é 1000."
    ),
)
def get_alerts(
    query: Annotated[AlertsQuery, Query()],
    repository: Repository,
) -> list[ReadingOut]:
    """Return alert readings ordered by timestamp, newest first."""
    documents = repository.alerts(query.level, query.from_, query.to, query.limit)
    return [ReadingOut.from_document(document) for document in documents]
