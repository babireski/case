"""Property test: /api/readings and /api/alerts return exactly the readings that match the filters."""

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
DEFAULT_LIMIT = 100
LEVELS = ("NORMAL", "WARNING", "CRITICAL")


def _at(offset_ms: int) -> datetime:
    return BASE + timedelta(milliseconds=offset_ms)


@st.composite
def scenarios(draw: st.DrawFn) -> dict[str, Any]:
    """Draw readings with unique millisecond timestamps and a set of valid filters."""
    offsets = draw(st.lists(st.integers(0, SPAN_MS), unique=True, max_size=60))
    readings = [
        {
            "identifier": draw(st.sampled_from(sorted(SENSORS))),
            "value": draw(st.floats(-1000, 1000, allow_nan=False, allow_infinity=False)),
            "timestamp": _at(offset),
            "level": draw(st.sampled_from(LEVELS)),
        }
        for offset in offsets
    ]
    bound = st.one_of(st.none(), st.integers(-10, SPAN_MS + 10))
    first, second = draw(bound), draw(bound)
    if first is not None and second is not None and first > second:
        first, second = second, first
    return {
        "readings": readings,
        "sensor": draw(st.one_of(st.none(), st.sampled_from(sorted(SENSORS)))),
        "start": first,
        "end": second,
        "level": draw(st.one_of(st.none(), st.sampled_from(("WARNING", "CRITICAL")))),
        "limit": draw(st.one_of(st.none(), st.integers(1, 50))),
    }


def _expected(
    readings: list[dict[str, Any]],
    sensor: str | None,
    start: int | None,
    end: int | None,
    levels: tuple[str, ...],
    limit: int | None,
) -> list[tuple[str, str, str]]:
    """Reference model: filter, sort newest first, truncate."""
    selected = [
        reading
        for reading in readings
        if (sensor is None or reading["identifier"] == sensor)
        and (start is None or reading["timestamp"] >= _at(start))
        and (end is None or reading["timestamp"] <= _at(end))
        and reading["level"] in levels
    ]
    selected.sort(key=lambda reading: reading["timestamp"], reverse=True)
    return [
        (reading["identifier"], reading["timestamp"].isoformat(), reading["level"])
        for reading in selected[: limit or DEFAULT_LIMIT]
    ]


def _summary(body: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    return [
        (item["identifier"], datetime.fromisoformat(item["timestamp"]).astimezone(timezone.utc).isoformat(), item["level"])
        for item in body
    ]


@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(scenario=scenarios())
def test_filters_return_exactly_the_matching_readings(scenario: dict[str, Any]) -> None:
    """Both endpoints return the matching readings, newest first, up to the limit."""
    collection = mongomock.MongoClient(tz_aware=True)["telemetry"][READINGS_COLLECTION]
    if scenario["readings"]:
        collection.insert_many([dict(reading) for reading in scenario["readings"]])
    repository = ReadingsRepository(collection.database)

    app = create_app()
    app.dependency_overrides[get_readings_repository] = lambda: repository
    app.dependency_overrides[get_current_user] = lambda: "test"
    client = TestClient(app)

    common: dict[str, str | int] = {}
    if scenario["start"] is not None:
        common["from"] = _at(scenario["start"]).isoformat()
    if scenario["end"] is not None:
        common["to"] = _at(scenario["end"]).isoformat()
    if scenario["limit"] is not None:
        common["limit"] = scenario["limit"]

    readings_params = dict(common)
    if scenario["sensor"] is not None:
        readings_params["sensor"] = scenario["sensor"]
    response = client.get("/api/readings", params=readings_params)
    assert response.status_code == 200
    assert _summary(response.json()) == _expected(
        scenario["readings"], scenario["sensor"], scenario["start"], scenario["end"], LEVELS, scenario["limit"]
    )

    alerts_params = dict(common)
    if scenario["level"] is not None:
        alerts_params["level"] = scenario["level"]
    response = client.get("/api/alerts", params=alerts_params)
    assert response.status_code == 200
    body = response.json()
    assert all(item["level"] != "NORMAL" for item in body)
    levels = (scenario["level"],) if scenario["level"] else ("WARNING", "CRITICAL")
    assert _summary(body) == _expected(
        scenario["readings"], None, scenario["start"], scenario["end"], levels, scenario["limit"]
    )
