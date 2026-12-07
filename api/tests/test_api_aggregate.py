"""Example tests of GET /api/readings/aggregate: validation, errors and per-minute averages."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pymongo.database import Database
from pymongo.errors import ServerSelectionTimeoutError

from api.db import ReadingsRepository, get_readings_repository
from api.authentication import get_current_user
from api.main import create_app

PATH = "/api/readings/aggregate"
DATABASE_DOWN = {"detail": "Banco de dados indisponível"}
NUMERIC_IDENTIFIERS = ("S01", "S02", "S05", "S07", "S08", "S09", "S10")
NOON = datetime(2025, 3, 10, 12, 0, tzinfo=timezone.utc)


class UnusedRepository:
    """Repository that fails the test if the endpoint reaches the database."""

    def aggregate(self, *arguments: Any) -> Any:
        raise AssertionError("the database must not be queried for an invalid request")


class DownRepository:
    """Repository that fails as if MongoDB were unreachable."""

    def aggregate(self, *arguments: Any) -> Any:
        raise ServerSelectionTimeoutError("MongoDB is down")


def make_client(repository: Any) -> TestClient:
    """Return a test client of an application that uses the given repository."""
    app = create_app()
    app.dependency_overrides[get_readings_repository] = lambda: repository
    app.dependency_overrides[get_current_user] = lambda: "test"
    return TestClient(app)


def at(hour: int = 12, minute: int = 0, second: int = 0, millisecond: int = 0) -> datetime:
    """Return a UTC time on the fixed day."""
    return NOON.replace(hour=hour, minute=minute, second=second, microsecond=millisecond * 1000)


def iso(moment: datetime) -> str:
    return moment.isoformat()


def parse(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


# Validation and errors (no database needed)


@pytest.fixture
def validation_client() -> TestClient:
    return make_client(UnusedRepository())


@pytest.mark.parametrize("sensor", ["S03", "S04", "S06", "S99"])
def test_non_numeric_or_unknown_sensor_answers_422(
    validation_client: TestClient, sensor: str
) -> None:
    response = validation_client.get(PATH, params={"sensor": sensor})
    assert response.status_code == 422
    message = response.json()["detail"][0]["msg"]
    for identifier in NUMERIC_IDENTIFIERS:
        assert identifier in message
    for identifier in ("S03", "S04", "S06"):
        assert identifier not in message


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"sensor": "S01", "limit": 0},
        {"sensor": "S01", "limit": 1441},
        {"sensor": "S01", "from": iso(at(13)), "to": iso(at(12))},
        {"sensor": "S01", "from": "1700000000"},
        {"sensor": "S01", "unknown": "x"},
    ],
    ids=["missing-sensor", "limit-0", "limit-1441", "from-after-to", "numeric-from", "unknown"],
)
def test_invalid_request_answers_422(validation_client: TestClient, params: dict) -> None:
    assert validation_client.get(PATH, params=params).status_code == 422


def test_database_down_answers_503() -> None:
    response = make_client(DownRepository()).get(PATH, params={"sensor": "S01"})
    assert response.status_code == 503
    assert response.json() == DATABASE_DOWN


def test_openapi_lists_the_aggregate_endpoint_with_from() -> None:
    paths = make_client(UnusedRepository()).get("/openapi.json").json()["paths"]
    assert PATH in paths
    names = [parameter["name"] for parameter in paths[PATH]["get"]["parameters"]]
    assert "from" in names
    assert "from_" not in names


# Per-minute averages on a real MongoDB


@pytest.fixture
def repository(mongo_database: Database) -> ReadingsRepository:
    return ReadingsRepository(mongo_database)


def insert(repository: ReadingsRepository, identifier: str, moment: datetime, value: Any) -> None:
    repository.collection.insert_one(
        {"identifier": identifier, "value": value, "timestamp": moment, "level": "NORMAL"}
    )


def fixed_set(repository: ReadingsRepository) -> None:
    """Insert S01 over three minutes (none at 12:02) and S02 at the same times."""
    for moment, value in [
        (at(12, 0, 5), 10),
        (at(12, 0, 25), 20),
        (at(12, 0, 45), 30),
        (at(12, 1, 10), 5),
        (at(12, 3, 0), 1),
        (at(12, 3, 30), 2),
    ]:
        insert(repository, "S01", moment, value)
        insert(repository, "S02", moment, 1000 + value)


def points(response: Any) -> list[tuple[datetime, float, int]]:
    assert response.status_code == 200
    return [(parse(item["minute"]), item["average"], item["count"]) for item in response.json()]


@pytest.mark.mongo
def test_per_minute_averages_on_a_fixed_set(repository: ReadingsRepository) -> None:
    fixed_set(repository)
    response = make_client(repository).get(
        PATH, params={"sensor": "S01", "from": iso(at(12)), "to": iso(at(13))}
    )
    assert points(response) == [(at(12, 0), 20.0, 3), (at(12, 1), 5.0, 1), (at(12, 3), 1.5, 2)]
    assert set(response.json()[0]) == {"minute", "average", "count"}
    assert all(parse(item["minute"]).utcoffset() == timedelta(0) for item in response.json())


@pytest.mark.mongo
def test_other_sensor_is_aggregated_separately(repository: ReadingsRepository) -> None:
    fixed_set(repository)
    response = make_client(repository).get(
        PATH, params={"sensor": "S02", "from": iso(at(12)), "to": iso(at(13))}
    )
    assert points(response) == [
        (at(12, 0), 1020.0, 3),
        (at(12, 1), 1005.0, 1),
        (at(12, 3), 1001.5, 2),
    ]


@pytest.mark.mongo
def test_minute_boundaries(repository: ReadingsRepository) -> None:
    insert(repository, "S01", at(12, 0, 0, 0), 1)
    insert(repository, "S01", at(12, 0, 59, 999), 3)
    insert(repository, "S01", at(12, 1, 0, 0), 10)
    response = make_client(repository).get(
        PATH, params={"sensor": "S01", "from": iso(at(12)), "to": iso(at(13))}
    )
    assert points(response) == [(at(12, 0), 2.0, 2), (at(12, 1), 10.0, 1)]


@pytest.mark.mongo
def test_period_bounds_are_inclusive(repository: ReadingsRepository) -> None:
    fixed_set(repository)
    response = make_client(repository).get(
        PATH,
        params={"sensor": "S01", "from": iso(at(12, 0, 25)), "to": iso(at(12, 3, 0))},
    )
    assert points(response) == [(at(12, 0), 25.0, 2), (at(12, 1), 5.0, 1), (at(12, 3), 1.0, 1)]


@pytest.mark.mongo
def test_limit_keeps_the_newest_minutes_in_ascending_order(
    repository: ReadingsRepository,
) -> None:
    fixed_set(repository)
    response = make_client(repository).get(
        PATH, params={"sensor": "S01", "from": iso(at(12)), "to": iso(at(13)), "limit": 2}
    )
    assert points(response) == [(at(12, 1), 5.0, 1), (at(12, 3), 1.5, 2)]


@pytest.mark.mongo
def test_integer_values_average_as_float(repository: ReadingsRepository) -> None:
    insert(repository, "S09", at(12, 0, 10), 2)
    insert(repository, "S09", at(12, 0, 20), 3)
    response = make_client(repository).get(
        PATH, params={"sensor": "S09", "from": iso(at(12)), "to": iso(at(13))}
    )
    assert points(response) == [(at(12, 0), 2.5, 2)]
    assert isinstance(response.json()[0]["average"], float)
    assert isinstance(response.json()[0]["count"], int)


@pytest.mark.mongo
def test_default_period_is_the_last_limit_minutes(repository: ReadingsRepository) -> None:
    now = datetime.now(timezone.utc)
    insert(repository, "S01", now - timedelta(minutes=1), 7)
    insert(repository, "S01", now - timedelta(minutes=90), 99)
    response = make_client(repository).get(PATH, params={"sensor": "S01", "limit": 60})
    result = points(response)
    assert [(average, count) for _, average, count in result] == [(7.0, 1)]
    assert result[0][0] == (now - timedelta(minutes=1)).replace(second=0, microsecond=0)
