"""Example tests of the server-sent events stream of new readings."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pymongo.errors import ServerSelectionTimeoutError

from api.authentication import get_clock
from api.config import Settings, get_settings
from api.db import get_readings_repository
from api.main import create_app
from api.stream import DATABASE_UNAVAILABLE, StreamTiming, get_stream_timing, stream_events

T0 = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
POLL_INTERVAL = 1.0
KEEPALIVE_INTERVAL = 15.0

USER = "boss"
SECRET = "test-signing-key-with-more-than-32-bytes"


def reading(identifier: str, value: Any, timestamp: datetime, level: str = "NORMAL") -> dict[str, Any]:
    return {"identifier": identifier, "value": value, "timestamp": timestamp, "level": level}


class FakeRepository:
    """In-memory repository with the two queries the stream uses."""

    def __init__(self, documents: list[dict[str, Any]] | None = None) -> None:
        self.documents = list(documents or [])
        self.failing = False

    def latest(self) -> list[dict[str, Any]]:
        if self.failing:
            raise ServerSelectionTimeoutError("down")
        newest: dict[str, dict[str, Any]] = {}
        for document in self.documents:
            current = newest.get(document["identifier"])
            if current is None or document["timestamp"] >= current["timestamp"]:
                newest[document["identifier"]] = document
        return sorted(newest.values(), key=lambda d: d["identifier"])

    def since(self, timestamp: datetime, limit: int) -> list[dict[str, Any]]:
        if self.failing:
            raise ServerSelectionTimeoutError("down")
        found = [d for d in self.documents if d["timestamp"] >= timestamp]
        found.sort(key=lambda d: (d["timestamp"], d["identifier"]))
        return found[:limit]


class Script:
    """Fake clock and disconnect switch. `hooks[k]` runs right after the k-th sleep."""

    def __init__(self, polls: int, hooks: dict[int, Callable[[], None]] | None = None) -> None:
        self.polls = polls
        self.hooks = hooks or {}
        self.sleeps = 0
        self.clock = 0.0

    async def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.clock += seconds
        hook = self.hooks.get(self.sleeps)
        if hook is not None:
            hook()

    async def is_disconnected(self) -> bool:
        return self.sleeps >= self.polls

    def timing(self) -> StreamTiming:
        return StreamTiming(
            poll_interval=POLL_INTERVAL,
            keepalive_interval=KEEPALIVE_INTERVAL,
            sleep=self.sleep,
            monotonic=lambda: self.clock,
            now=lambda: T0,
        )


def run_stream(repository: FakeRepository, script: Script) -> list[str]:
    """Run the generator until the script disconnects and return its chunks."""

    async def collect() -> list[str]:
        return [
            chunk
            async for chunk in stream_events(repository, script.is_disconnected, script.timing())  # type: ignore[arg-type]
        ]

    return asyncio.run(asyncio.wait_for(collect(), timeout=10))


def parse(chunks: list[str]) -> list[dict[str, Any]]:
    """Turn the chunks into dicts with the event name, id and decoded data."""
    events = []
    for chunk in chunks:
        assert chunk.endswith("\n\n")
        parsed: dict[str, Any] = {"raw": chunk}
        for line in chunk.strip("\n").split("\n"):
            if line.startswith("event: "):
                parsed["event"] = line[len("event: ") :]
            elif line.startswith("id: "):
                parsed["id"] = line[len("id: ") :]
            elif line.startswith("data: "):
                parsed["data"] = json.loads(line[len("data: ") :])
            elif line.startswith("retry: "):
                parsed["retry"] = int(line[len("retry: ") :])
            elif line.startswith(":"):
                parsed["comment"] = line[1:].strip()
        events.append(parsed)
    return events


def of_type(events: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [e for e in events if e.get("event") == name]


# Generator


def test_starts_with_retry_then_snapshot_of_latest_reading_per_sensor() -> None:
    repository = FakeRepository(
        [
            reading("S01", 800.0, T0 - timedelta(seconds=2)),
            reading("S01", 810.5, T0 - timedelta(seconds=1)),
            reading("S02", 120.0, T0 - timedelta(seconds=1)),
        ]
    )
    events = parse(run_stream(repository, Script(polls=1)))
    assert events[0] == {"raw": "retry: 3000\n\n", "retry": 3000}
    assert len(events) == 2
    assert events[1]["event"] == "snapshot"
    assert [(r["identifier"], r["value"]) for r in events[1]["data"]] == [
        ("S01", 810.5),
        ("S02", 120.0),
    ]


def test_new_reading_is_sent_as_one_reading_event() -> None:
    repository = FakeRepository([reading("S01", 800.0, T0)])
    new_timestamp = T0 + timedelta(seconds=1)
    script = Script(
        polls=3,
        hooks={1: lambda: repository.documents.append(reading("S01", 900.0, new_timestamp, "WARNING"))},
    )
    events = parse(run_stream(repository, script))
    readings = of_type(events, "reading")
    assert len(readings) == 1
    assert readings[0]["id"] == new_timestamp.isoformat()
    assert readings[0]["data"] == {
        "identifier": "S01",
        "value": 900.0,
        "timestamp": "2025-01-01T12:00:01Z",
        "level": "WARNING",
    }


def test_cycle_split_across_two_polls_is_sent_exactly_once() -> None:
    repository = FakeRepository()
    cycle = T0 + timedelta(seconds=1)
    identifiers = [f"S{number:02d}" for number in range(1, 11)]

    def insert(names: list[str]) -> Callable[[], None]:
        return lambda: repository.documents.extend(reading(n, 1, cycle) for n in names)

    script = Script(polls=4, hooks={1: insert(identifiers[:5]), 2: insert(identifiers[5:])})
    events = parse(run_stream(repository, script))
    sent = [e["data"]["identifier"] for e in of_type(events, "reading")]
    assert sorted(sent) == identifiers
    assert len(sent) == 10


def test_reading_older_than_the_cursor_is_not_sent() -> None:
    repository = FakeRepository([reading("S01", 800.0, T0)])
    script = Script(
        polls=3,
        hooks={1: lambda: repository.documents.append(reading("S02", 5.0, T0 - timedelta(seconds=5)))},
    )
    events = parse(run_stream(repository, script))
    assert of_type(events, "reading") == []


def test_outage_sends_one_error_then_status_and_pending_readings() -> None:
    repository = FakeRepository([reading("S01", 800.0, T0)])
    pending = reading("S01", 850.0, T0 + timedelta(seconds=2))

    def fail() -> None:
        repository.failing = True
        repository.documents.append(pending)

    def recover() -> None:
        repository.failing = False

    script = Script(polls=5, hooks={1: fail, 4: recover})
    events = parse(run_stream(repository, script))
    names = [e.get("event") for e in events]
    assert names == [None, "snapshot", "error", "status", "reading"]
    assert of_type(events, "error")[0]["data"] == {"detail": DATABASE_UNAVAILABLE}
    assert of_type(events, "status")[0]["data"] == {"database": "ok"}
    assert of_type(events, "reading")[0]["data"]["value"] == 850.0


def test_failing_snapshot_is_retried_without_crashing() -> None:
    repository = FakeRepository([reading("S01", 800.0, T0)])
    repository.failing = True

    def recover() -> None:
        repository.failing = False

    events = parse(run_stream(repository, Script(polls=3, hooks={1: recover})))
    assert [e.get("event") for e in events] == [None, "error", "status", "snapshot"]
    assert of_type(events, "snapshot")[0]["data"][0]["identifier"] == "S01"


def test_keep_alive_comment_is_sent_after_the_interval_of_silence() -> None:
    events = parse(run_stream(FakeRepository(), Script(polls=20)))
    comments = [e for e in events if "comment" in e]
    assert len(comments) == 1
    assert comments[0]["raw"] == ": keep-alive\n\n"


def test_stream_stops_when_the_client_disconnects() -> None:
    script = Script(polls=0)
    chunks = run_stream(FakeRepository([reading("S01", 1, T0)]), script)
    assert chunks == ["retry: 3000\n\n"]
    assert script.sleeps == 0


# HTTP


class StopStream(Exception):
    """Raised by the fake sleep to end the response."""


def make_client(repository: FakeRepository, sleeps_allowed: int = 2) -> TestClient:
    settings = Settings(
        admin_user=USER,
        admin_password=SecretStr("secret"),
        jwt_secret=SecretStr(SECRET),
        token_minutes=15,
    )
    count = 0

    async def sleep(seconds: float) -> None:
        nonlocal count
        count += 1
        if count >= sleeps_allowed:
            raise StopStream

    timing = StreamTiming(sleep=sleep)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_clock] = lambda: lambda: T0
    app.dependency_overrides[get_readings_repository] = lambda: repository
    app.dependency_overrides[get_stream_timing] = lambda: timing
    return TestClient(app, raise_server_exceptions=False)


def token() -> str:
    claims = {"sub": USER, "iat": int(T0.timestamp()), "exp": int((T0 + timedelta(minutes=15)).timestamp())}
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_stream_without_token_answers_401() -> None:
    response = make_client(FakeRepository()).get("/api/stream")
    assert response.status_code == 401
    assert response.json() == {"detail": "Token ausente ou inválido"}
    assert "text/event-stream" not in response.headers["content-type"]


def test_stream_with_token_answers_event_stream_with_snapshot() -> None:
    repository = FakeRepository([reading("S01", 800.0, T0)])
    client = make_client(repository)
    response = client.get("/api/stream", headers={"Authorization": f"Bearer {token()}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    assert "event: snapshot" in response.text
