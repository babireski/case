"""Simulation settings endpoints: the parameters document kept in MongoDB.

The file config/parameters.json is only the seed. It is copied into the
document `parameters` of the `settings` collection with `$setOnInsert`, so an
existing document is never overwritten, and it is read again by "reset".
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException

from api.authentication import get_clock, get_current_user
from api.config import Settings, get_settings
from api.db import SettingsRepository, get_settings_repository
from api.schemas import ErrorOut, SchemaOut, SectionOut, SettingsOut
from shared import parameters as shared_parameters
from shared.parameters import SCHEMA, SECTIONS

logger = logging.getLogger(__name__)

DATABASE_UNAVAILABLE = "Banco de dados indisponível"
INTERNAL_ERROR = "Erro interno"
UNKNOWN_SECTION = "Seção desconhecida"

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"model": ErrorOut, "description": "Token ausente ou inválido"}},
)

Repository = Annotated[SettingsRepository, Depends(get_settings_repository)]
Configuration = Annotated[Settings, Depends(get_settings)]
Clock = Annotated[Callable[[], datetime], Depends(get_clock)]

NOT_FOUND = {404: {"model": ErrorOut, "description": UNKNOWN_SECTION}}
UNAVAILABLE = {503: {"model": ErrorOut, "description": DATABASE_UNAVAILABLE}}


def check_section(section: str) -> str:
    """Return the section name, or answer 404 when it is not one of the eight sections."""
    if section not in SECTIONS:
        raise HTTPException(status_code=404, detail=UNKNOWN_SECTION)
    return section


Section = Annotated[str, Depends(check_section)]


def as_utc(value: datetime) -> datetime:
    """Return the datetime as UTC. MongoDB gives naive values, which are UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def read_file(settings: Settings) -> dict[str, Any]:
    """Return the parameters file in the JSON shape, or answer 500 when it cannot be used."""
    try:
        return shared_parameters.serialize(shared_parameters.load(settings.parameters_file))
    except (OSError, ValueError):
        logger.error("cannot read the parameters file %s", settings.parameters_file, exc_info=True)
        raise HTTPException(status_code=500, detail=INTERNAL_ERROR) from None


def stored_document(
    repository: SettingsRepository, settings: Settings, clock: Callable[[], datetime]
) -> dict[str, Any]:
    """Return the parameters document, seeding it from the file when it does not exist."""
    document = repository.find()
    if document is None:
        repository.seed(read_file(settings), clock())
        # A concurrent seed may have won; both write the same file, so read it back.
        document = repository.find()
    if document is None:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE)
    try:
        shared_parameters.validate(document["parameters"])
        as_utc(document["updated_at"])
    except (KeyError, TypeError, ValueError, AttributeError):
        logger.error("the stored parameters document is invalid", exc_info=True)
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from None
    return document


@router.get(
    "",
    response_model=SettingsOut,
    summary="Parâmetros da simulação",
    description=(
        "Retorna as oito seções gravadas. Se o documento ainda não existe, ele é criado "
        "a partir de `config/parameters.json`."
    ),
    responses=UNAVAILABLE,
)
def get_all(repository: Repository, settings: Configuration, clock: Clock) -> SettingsOut:
    """Return every section of the stored parameters."""
    document = stored_document(repository, settings, clock)
    return SettingsOut(
        parameters={name: document["parameters"][name] for name in SECTIONS},
        updated_at=as_utc(document["updated_at"]),
    )


@router.get(
    "/schema",
    response_model=SchemaOut,
    summary="Metadados dos parâmetros",
    description="Retorna rótulo, unidade, limites e efeito de cada seção e campo.",
)
def get_schema() -> dict[str, Any]:
    """Return the description of the sections and fields."""
    return SCHEMA


@router.get(
    "/{section}",
    response_model=SectionOut,
    summary="Uma seção dos parâmetros",
    responses={**NOT_FOUND, **UNAVAILABLE},
)
def get_section(
    section: Section, repository: Repository, settings: Configuration, clock: Clock
) -> SectionOut:
    """Return one section of the stored parameters."""
    document = stored_document(repository, settings, clock)
    return SectionOut(
        section=section,
        data=document["parameters"][section],
        updated_at=as_utc(document["updated_at"]),
    )


@router.put(
    "/{section}",
    response_model=SectionOut,
    summary="Salvar uma seção dos parâmetros",
    description=(
        "Troca a seção pelo JSON enviado, depois de validar o conjunto completo. "
        "Dados inválidos geram 422 com o caminho do campo e o motivo."
    ),
    responses={
        **NOT_FOUND,
        **UNAVAILABLE,
        422: {"model": ErrorOut, "description": "Parâmetro inválido, com o caminho do campo"},
    },
)
def put_section(
    section: Section,
    data: Annotated[Any, Body()],
    repository: Repository,
    settings: Configuration,
    clock: Clock,
) -> SectionOut:
    """Validate the new section together with the stored ones and save it."""
    document = stored_document(repository, settings, clock)
    current = shared_parameters.validate(document["parameters"])
    try:
        replaced = shared_parameters.replace(current, section, data)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    saved = shared_parameters.serialize(replaced)[section]
    now = clock()
    repository.set_section(section, saved, now)
    return SectionOut(section=section, data=saved, updated_at=as_utc(now))


@router.post(
    "/{section}/reset",
    response_model=SectionOut,
    summary="Restaurar o padrão de uma seção",
    description="Regrava a seção com a do arquivo `config/parameters.json` e a retorna.",
    responses={**NOT_FOUND, **UNAVAILABLE},
)
def reset_section(
    section: Section, repository: Repository, settings: Configuration, clock: Clock
) -> SectionOut:
    """Overwrite one section of the stored parameters with the one from the file."""
    stored_document(repository, settings, clock)
    data = read_file(settings)[section]
    now = clock()
    repository.set_section(section, data, now)
    return SectionOut(section=section, data=data, updated_at=as_utc(now))
