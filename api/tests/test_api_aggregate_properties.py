"""Property test: /api/readings/aggregate returns the per-minute averages of a reference model."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pymongo.database import Database

from api.db import ReadingsRepository, get_readings_repository
from api.authentication import get_current_user
from api.main import create_app
from shared.sensors import NUMERIC

pytestmark = pytest.mark.mongo

BASE = datetime(2024, 1, 1, tzinfo=timezone.utc)
MINUTES = 5
MAXIMUM_LIMIT = 1440


@st.composite
def scenarios(draw: st.DrawFn) -> dict[str, Any]:
    """Draw readings of several sensors over a few minutes, with a sensor to aggregate."""
    sensor = draw(st.sampled_from(NUMERIC))
    millisecond = st.one_of(st.sampled_from([0, 1, 59_999]), st.integers(0, 59_999))
    value = st.one_of(
        st.floats(-1000, 1000, allow_nan=False, allow_infinity=False),
        st.integers(-1000, 1000),
    )
    readings = draw(
        st.lists(
            st.fixed_dictionaries(
                {
                    "identifier": st.sampled_from(sorted(NUMERIC)),
                    "minute": st.integers(0, MINUTES - 1),
                    "millisecond": millisecond,
                    "value": value,
                }
            ),
            max_size=40,
        )
    )
    return {"sensor": sensor, "readings": readings}


def _timestamp(reading: dict[str, Any]) -> datetime:
    return BASE + timedelta(minutes=reading["minute"], milliseconds=reading["millisecond"])


def _expected(readings: list[dict[str, Any]], sensor: str) -> list[tuple[datetime, float, int]]:
    """Reference model: group the sensor's readings by minute, oldest first."""
    groups: dict[datetime, list[float]] = {}
    for reading in readings:
        if reading["identifier"] == sensor:
            minute = _timestamp(reading).replace(second=0, microsecond=0)
            groups.setdefault(minute, []).append(float(reading["value"]))
    return [(minute, math.fsum(values) / len(values), len(values)) for minute, values in sorted(groups.items())]


def _query(repository: ReadingsRepository, scenario: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    repository.collection.delete_many({})
    if scenario["readings"]:
        repository.collection.insert_many(
            [
                {
                    "identifier": reading["identifier"],
                    "value": reading["value"],
                    "timestamp": _timestamp(reading),
                    "level": "NORMAL",
                }
                for reading in scenario["readings"]
            ]
        )
    app = create_app()
    app.dependency_overrides[get_readings_repository] = lambda: repository
    app.dependency_overrides[get_current_user] = lambda: "test"
    response = TestClient(app).get(
        "/api/readings/aggregate",
        params={
            "sensor": scenario["sensor"],
            "from": BASE.isoformat(),
            "to": (BASE + timedelta(minutes=MINUTES)).isoformat(),
            "limit": limit,
        },
    )
    assert response.status_code == 200
    return response.json()


def _assert_matches(body: list[dict[str, Any]], expected: list[tuple[datetime, float, int]]) -> None:
    assert [datetime.fromisoformat(point["minute"]) for point in body] == [minute for minute, _, _ in expected]
    assert [point["count"] for point in body] == [count for _, _, count in expected]
    for point, (_, average, _) in zip(body, expected):
        assert math.isclose(point["average"], average, rel_tol=1e-9, abs_tol=1e-9)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(scenario=scenarios())
def test_aggregate_equals_reference_averages(mongo_database: Database, scenario: dict[str, Any]) -> None:
    """Every minute bucket has the reference average and count, oldest first; other sensors are ignored."""
    body = _query(ReadingsRepository(mongo_database), scenario, MAXIMUM_LIMIT)
    _assert_matches(body, _expected(scenario["readings"], scenario["sensor"]))


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(scenario=scenarios(), limit=st.integers(1, MINUTES + 1))
def test_limit_keeps_the_newest_minutes(mongo_database: Database, scenario: dict[str, Any], limit: int) -> None:
    """With a limit, only the newest minutes are returned, still oldest first."""
    body = _query(ReadingsRepository(mongo_database), scenario, limit)
    _assert_matches(body, _expected(scenario["readings"], scenario["sensor"])[-limit:])
