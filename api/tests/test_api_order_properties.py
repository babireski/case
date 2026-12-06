"""Property tests for the ordering and size of the readings and alerts responses."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import mongomock
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from api.db import ReadingsRepository, get_readings_repository
from api.authentication import get_current_user
from api.main import create_app

SENSORS = ["S01", "S02", "S03", "S04"]
LEVELS = ["NORMAL", "WARNING", "CRITICAL"]
ALERT_LEVELS = {"WARNING", "CRITICAL"}
DEFAULT_LIMIT = 100

EPOCH = datetime(2024, 1, 1, tzinfo=timezone.utc)

# Narrow range in milliseconds so that equal timestamps are common.
timestamps = st.integers(min_value=0, max_value=300).map(lambda ms: EPOCH + timedelta(milliseconds=ms))

documents = st.fixed_dictionaries(
    {
        "identifier": st.sampled_from(SENSORS),
        "value": st.floats(min_value=0, max_value=1000, allow_nan=False),
        "timestamp": timestamps,
        "level": st.sampled_from(LEVELS),
    }
)


def make_client(readings: list[dict]) -> TestClient:
    """Build an app backed by a fresh in-memory collection holding the readings."""
    database = mongomock.MongoClient()["telemetry"]
    if readings:
        # MongoDB stores datetimes as naive UTC.
        database["readings"].insert_many(
            [{**reading, "timestamp": reading["timestamp"].replace(tzinfo=None)} for reading in readings]
        )
    app = create_app()
    app.dependency_overrides[get_readings_repository] = lambda: ReadingsRepository(database)
    app.dependency_overrides[get_current_user] = lambda: "test"
    return TestClient(app)


def assert_non_increasing(body: list[dict]) -> None:
    """Check that the timestamps of a response never increase along the list."""
    parsed = [datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00")) for item in body]
    assert all(earlier >= later for earlier, later in zip(parsed, parsed[1:]))


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    readings=st.lists(documents, max_size=40),
    sensor=st.none() | st.sampled_from(SENSORS),
    limit=st.none() | st.integers(min_value=1, max_value=60),
)
def test_readings_are_ordered_newest_first(readings, sensor, limit):
    """Readings come back with non-increasing timestamps and the expected count."""
    client = make_client(readings)
    params: dict[str, object] = {}
    if sensor is not None:
        params["sensor"] = sensor
    if limit is not None:
        params["limit"] = limit

    response = client.get("/api/readings", params=params)

    assert response.status_code == 200
    body = response.json()
    assert_non_increasing(body)
    matching = [r for r in readings if sensor is None or r["identifier"] == sensor]
    assert len(body) == min(limit or DEFAULT_LIMIT, len(matching))


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    readings=st.lists(documents, max_size=40),
    limit=st.none() | st.integers(min_value=1, max_value=60),
)
def test_alerts_are_ordered_newest_first(readings, limit):
    """Alerts come back with non-increasing timestamps and the expected count."""
    client = make_client(readings)
    params = {} if limit is None else {"limit": limit}

    response = client.get("/api/alerts", params=params)

    assert response.status_code == 200
    body = response.json()
    assert_non_increasing(body)
    matching = [r for r in readings if r["level"] in ALERT_LEVELS]
    assert len(body) == min(limit or DEFAULT_LIMIT, len(matching))
