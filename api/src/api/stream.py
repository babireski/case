"""Server-sent events stream of new readings.

Protocol, in order:

* `retry: 3000` tells the client how long to wait before reconnecting.
* `event: snapshot`: the latest reading of each sensor, as a JSON list.
* `event: reading`: one new reading per event, oldest first. The `id` is its timestamp.
* `event: error`: MongoDB failed. Sent once per outage; the stream stays open and retries.
* `event: status`: `{"database": "ok"}`, sent when MongoDB answers again after an error.
* `: keep-alive` comments keep proxies from closing an idle connection.

The token is read from the `Authorization` header only, never from the query string:
URLs end up in access logs, proxy logs and browser history. Browser clients use a
fetch-based SSE client (not `EventSource`, which cannot set headers). The token is
checked when the stream opens and not again while it runs.

Cursor: the stream remembers the newest timestamp sent and the sensors already sent at
that exact timestamp. Each poll asks for `timestamp >= cursor` and drops those sensors.
A strict `>` would lose readings of the same cycle (they share one timestamp) that are
inserted after a poll. Readings that arrive with a timestamp older than the cursor are
not sent.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool

from api.authentication import get_current_user
from api.db import ReadingsRepository, get_readings_repository
from api.schemas import ErrorOut, ReadingOut

logger = logging.getLogger(__name__)

RETRY_MS = 3000
BATCH_LIMIT = 500
DATABASE_UNAVAILABLE = "Banco de dados indisponível"
READINGS_ADAPTER = TypeAdapter(list[ReadingOut])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class StreamTiming:
    """Clocks and delays of the stream. Replaced in tests to run it without waiting."""

    poll_interval: float = 1.0  # Seconds between database queries.
    keepalive_interval: float = 15.0  # Seconds of silence before a keep-alive comment.
    sleep: Callable[[float], Awaitable[Any]] = field(default=asyncio.sleep)
    monotonic: Callable[[], float] = field(default=time.monotonic)
    now: Callable[[], datetime] = field(default=_utc_now)


def get_stream_timing() -> StreamTiming:
    """Return the timing of the stream. Dependency, replaced in tests."""
    return StreamTiming()


def format_event(event: str | None, data: str, event_id: str | None = None) -> str:
    """Format one server-sent event. `data` must be a single line (JSON)."""
    lines = []
    if event is not None:
        lines.append(f"event: {event}")
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"data: {data}")
    return "\n".join(lines) + "\n\n"


def _reading_event(reading: ReadingOut) -> str:
    return format_event("reading", reading.model_dump_json(), reading.timestamp.isoformat())


async def stream_events(
    repository: ReadingsRepository,
    is_disconnected: Callable[[], Awaitable[bool]],
    timing: StreamTiming,
) -> AsyncIterator[str]:
    """Yield the formatted events until the client disconnects."""
    yield f"retry: {RETRY_MS}\n\n"
    cursor: datetime | None = None  # Newest timestamp sent; None until the snapshot is sent.
    sent_at_cursor: set[str] = set()  # Sensors already sent with exactly that timestamp.
    started_at = timing.now()
    in_outage = False
    last_output = timing.monotonic()

    while not await is_disconnected():
        output: list[str] = []
        try:
            if cursor is None:
                documents = await run_in_threadpool(repository.latest)
                readings = [ReadingOut.from_document(document) for document in documents]
                if in_outage:
                    output.append(format_event("status", json.dumps({"database": "ok"})))
                    in_outage = False
                output.append(
                    format_event("snapshot", READINGS_ADAPTER.dump_json(readings).decode())
                )
                # With no data yet, only readings from the moment of connection are sent.
                cursor = max((r.timestamp for r in readings), default=started_at)
                sent_at_cursor = {r.identifier for r in readings if r.timestamp == cursor}
            else:
                documents = await run_in_threadpool(repository.since, cursor, BATCH_LIMIT)
                if in_outage:
                    output.append(format_event("status", json.dumps({"database": "ok"})))
                    in_outage = False
                for document in documents:
                    reading = ReadingOut.from_document(document)
                    if reading.timestamp == cursor and reading.identifier in sent_at_cursor:
                        continue
                    if reading.timestamp > cursor:
                        cursor = reading.timestamp
                        sent_at_cursor = set()
                    sent_at_cursor.add(reading.identifier)
                    output.append(_reading_event(reading))
        except PyMongoError as error:
            if not in_outage:
                in_outage = True
                logger.warning("Stream: MongoDB unavailable (%s)", type(error).__name__)
                output.append(format_event("error", json.dumps({"detail": DATABASE_UNAVAILABLE})))

        if output:
            last_output = timing.monotonic()
            for chunk in output:
                yield chunk
        elif timing.monotonic() - last_output >= timing.keepalive_interval:
            last_output = timing.monotonic()
            yield ": keep-alive\n\n"
        await timing.sleep(timing.poll_interval)


router = APIRouter(
    prefix="/api",
    tags=["stream"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"model": ErrorOut, "description": "Token ausente ou inválido"}},
)


@router.get(
    "/stream",
    response_class=StreamingResponse,
    summary="Leituras em tempo real (SSE)",
    description=(
        "Fluxo `text/event-stream`. Envia primeiro o evento `snapshot` (última leitura de cada "
        "sensor) e depois um evento `reading` por nova leitura. Se o banco falhar, envia um "
        "evento `error` e continua tentando; ao voltar, envia `status`. O token vai somente no "
        "cabeçalho `Authorization`."
    ),
)
async def get_stream(
    request: Request,
    repository: Annotated[ReadingsRepository, Depends(get_readings_repository)],
    timing: Annotated[StreamTiming, Depends(get_stream_timing)],
) -> StreamingResponse:
    """Stream new readings as server-sent events."""
    return StreamingResponse(
        stream_events(repository, request.is_disconnected, timing),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
