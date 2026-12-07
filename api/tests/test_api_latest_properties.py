"""Property test: /api/readings/latest returns the newest reading of each sensor present."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import mongomock
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from api.db import READINGS_COLLECTION, ReadingsRepository, get_readings_repository
from api.authentication import get_current_user
from api.main import create_app
from shared.sensors import SENSORS

BASE = datetime(2024, 1, 1, tzinfo=timezone.utc)
SPAN_MS = 5000
LEVELS = ("NORMAL", "WARNING", "CRITICAL")


def _at(offset_ms: int) -> datetime:
    return BASE + timedelta(milliseconds=offset_ms)


@st.composite
def readings_sets(draw: st.DrawFn) -> list[dict[str, Any]]:
    """Draw readings of a random subset of sensors, with unique timestamps per sensor.

    Every reading has a distinct value, and the list is in random order.
    """
    present = draw(st.lists(st.sampled_from(sorted(SENSORS)), unique=True, max_size=len(SENSORS)))
    readings: list[dict[str, Any]] = []
    for identifier in present:
        offsets = draw(st.lists(st.integers(0, SPAN_MS), unique=True, min_size=1, max_size=15))
        for offset in offsets:
            readings.append(
                {
                    "identifier": identifier,
                    "value": float(len(readings)),
                    "timestamp": _at(offset),
                    "level": draw(st.sampled_from(LEVELS)),
                }
            )
    return draw(st.permutations(readings))


def _expected(readings: list[dict[str, Any]]) -> list[tuple[str, str, float, str]]:
    """Reference model: the reading with the greatest timestamp per sensor, by identifier."""
    newest: dict[str, dict[str, Any]] = {}
    for reading in readings:
        current = newest.get(reading["identifier"])
        if current is None or reading["timestamp"] > current["timestamp"]:
            newest[reading["identifier"]] = reading
    return [
        (r["identifier"], r["timestamp"].isoformat(), r["value"], r["level"])
        for _, r in sorted(newest.items())
    ]


@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(readings=readings_sets())
def test_latest_returns_newest_reading_of_each_sensor(readings: list[dict[str, Any]]) -> None:
    """One item per present sensor, each the newest one, ordered by identifier."""
    collection = mongomock.MongoClient(tz_aware=True)["telemetry"][READINGS_COLLECTION]
    if readings:
        collection.insert_many([dict(reading) for reading in readings])
    repository = ReadingsRepository(collection.database)

    app = create_app()
    app.dependency_overrides[get_readings_repository] = lambda: repository
    app.dependency_overrides[get_current_user] = lambda: "test"
    response = TestClient(app).get("/api/readings/latest")

    assert response.status_code == 200
    body = response.json()
    actual = [
        (
            item["identifier"],
            datetime.fromisoformat(item["timestamp"]).astimezone(timezone.utc).isoformat(),
            item["value"],
            item["level"],
        )
        for item in body
    ]
    assert actual == _expected(readings)
    if not readings:
        assert body == []
