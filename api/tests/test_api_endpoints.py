"""Example tests of the API endpoints, settings and database name."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from api.config import Settings, get_settings
from api.db import ReadingsRepository, database_name, get_readings_repository
from api.authentication import get_current_user
from api.main import create_app

DATABASE_DOWN = {"detail": "Banco de dados indisponível"}
START = datetime(2025, 1, 1, tzinfo=timezone.utc)


class DownRepository:
    """Repository whose every operation fails as if MongoDB were unreachable."""

    def _fail(self, *arguments: Any) -> Any:
        raise ServerSelectionTimeoutError("MongoDB is down")

    ping = find = alerts = latest = _fail


class FlakyRepository:
    """Repository that fails on the first call and delegates to a working one afterwards."""

    def __init__(self, repository: ReadingsRepository) -> None:
        self.repository = repository
        self.failed = False

    def _check(self) -> None:
        if not self.failed:
            self.failed = True
            raise ServerSelectionTimeoutError("MongoDB is down")

    def find(self, *arguments: Any) -> list[dict[str, Any]]:
        self._check()
        return self.repository.find(*arguments)


def make_repository() -> ReadingsRepository:
    """Return an empty repository over an in-memory collection."""
    client = mongomock.MongoClient(tz_aware=True)
    return ReadingsRepository(client["telemetry"])


def make_client(repository: Any) -> TestClient:
    """Return a test client of an application that uses the given repository."""
    app = create_app()
    app.dependency_overrides[get_readings_repository] = lambda: repository
    app.dependency_overrides[get_current_user] = lambda: "test"
    return TestClient(app)


def reading(identifier: str, value: Any, timestamp: datetime, level: str = "NORMAL") -> dict:
    return {"identifier": identifier, "value": value, "timestamp": timestamp, "level": level}


@pytest.fixture
def repository() -> ReadingsRepository:
    return make_repository()


@pytest.fixture
def client(repository: ReadingsRepository) -> TestClient:
    return make_client(repository)


@pytest.fixture
def down_client() -> TestClient:
    return make_client(DownRepository())


# Health


def test_health_with_database_ok(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"api": "ok", "database": "ok"}


def test_health_with_database_down_is_not_503(down_client: TestClient) -> None:
    response = down_client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"api": "ok", "database": "unavailable"}


# Errors


@pytest.mark.parametrize("path", ["/api/readings", "/api/readings/latest", "/api/alerts"])
def test_database_down_answers_503(down_client: TestClient, path: str) -> None:
    response = down_client.get(path)
    assert response.status_code == 503
    assert response.json() == DATABASE_DOWN


def test_unexpected_error_answers_500_without_leaking_the_message() -> None:
    app: FastAPI = create_app()

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    response = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    assert response.json() == {"detail": "Erro interno"}
    assert "secret" not in response.text


def test_api_recovers_without_restart(repository: ReadingsRepository) -> None:
    repository.collection.insert_one(reading("S01", 20.5, START))
    client = make_client(FlakyRepository(repository))
    assert client.get("/api/readings").status_code == 503
    second = client.get("/api/readings")
    assert second.status_code == 200
    assert len(second.json()) == 1


# Readings


def test_default_limit_is_100(repository: ReadingsRepository, client: TestClient) -> None:
    repository.collection.insert_many(
        reading("S01", 20.0 + index, START + timedelta(seconds=index)) for index in range(150)
    )
    assert len(client.get("/api/readings").json()) == 100


def test_explicit_limit_returns_the_newest(
    repository: ReadingsRepository, client: TestClient
) -> None:
    repository.collection.insert_many(
        reading("S01", 20.0 + index, START + timedelta(seconds=index)) for index in range(10)
    )
    body = client.get("/api/readings", params={"limit": 3}).json()
    assert [item["value"] for item in body] == [29.0, 28.0, 27.0]


def test_sensor_filter(repository: ReadingsRepository, client: TestClient) -> None:
    repository.collection.insert_many(
        [reading("S01", 21.0, START), reading("S02", 5.0, START), reading("S01", 22.0, START)]
    )
    body = client.get("/api/readings", params={"sensor": "S02"}).json()
    assert [item["identifier"] for item in body] == ["S02"]


def test_period_bounds_are_inclusive(repository: ReadingsRepository, client: TestClient) -> None:
    times = [START + timedelta(hours=hour) for hour in range(5)]
    repository.collection.insert_many(
        reading("S01", 20.0 + index, moment) for index, moment in enumerate(times)
    )
    body = client.get(
        "/api/readings", params={"from": times[1].isoformat(), "to": times[3].isoformat()}
    ).json()
    assert [item["value"] for item in body] == [23.0, 22.0, 21.0]


def test_naive_period_is_read_as_utc(repository: ReadingsRepository, client: TestClient) -> None:
    repository.collection.insert_many(
        [reading("S01", 21.0, START), reading("S01", 22.0, START + timedelta(days=2))]
    )
    body = client.get("/api/readings", params={"from": "2025-01-02"}).json()
    assert [item["value"] for item in body] == [22.0]


def test_response_shape_and_utc_timestamp(
    repository: ReadingsRepository, client: TestClient
) -> None:
    repository.collection.insert_one(reading("S01", 20.5, START, "WARNING"))
    (item,) = client.get("/api/readings").json()
    assert set(item) == {"identifier", "value", "timestamp", "level"}
    assert item["level"] == "WARNING"
    parsed = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
    assert parsed == START
    assert parsed.utcoffset() == timedelta(0)


def test_value_types_are_preserved(repository: ReadingsRepository, client: TestClient) -> None:
    values = {
        "S01": 20.5,
        "S03": [0.1, 0.2, 0.3],
        "S04": "RUNNING",
        "S05": 7,
        "S06": True,
    }
    repository.collection.insert_many(
        reading(identifier, value, START) for identifier, value in values.items()
    )
    body = {item["identifier"]: item["value"] for item in client.get("/api/readings").json()}
    assert body == values
    assert isinstance(body["S01"], float)
    assert isinstance(body["S03"], list)
    assert isinstance(body["S04"], str)
    assert type(body["S05"]) is int
    assert body["S06"] is True


def test_latest_returns_one_newest_reading_per_sensor(
    repository: ReadingsRepository, client: TestClient
) -> None:
    repository.collection.insert_many(
        [
            reading("S02", 1.0, START),
            reading("S01", 20.0, START),
            reading("S01", 25.0, START + timedelta(hours=1)),
            reading("S02", 2.0, START + timedelta(hours=2)),
            reading("S01", 22.0, START + timedelta(minutes=30)),
        ]
    )
    body = client.get("/api/readings/latest").json()
    assert [(item["identifier"], item["value"]) for item in body] == [("S01", 25.0), ("S02", 2.0)]


# Alerts


def test_alerts_return_only_warning_and_critical(
    repository: ReadingsRepository, client: TestClient
) -> None:
    repository.collection.insert_many(
        [
            reading("S01", 900.0, START, "WARNING"),
            reading("S01", 100.0, START + timedelta(hours=1), "NORMAL"),
            reading("S02", 210.0, START + timedelta(hours=2), "CRITICAL"),
        ]
    )
    body = client.get("/api/alerts").json()
    assert [item["level"] for item in body] == ["CRITICAL", "WARNING"]


def test_alerts_level_filter(repository: ReadingsRepository, client: TestClient) -> None:
    repository.collection.insert_many(
        [reading("S01", 900.0, START, "WARNING"), reading("S02", 210.0, START, "CRITICAL")]
    )
    body = client.get("/api/alerts", params={"level": "CRITICAL"}).json()
    assert [item["identifier"] for item in body] == ["S02"]


def test_alerts_period(repository: ReadingsRepository, client: TestClient) -> None:
    times = [START + timedelta(hours=hour) for hour in range(4)]
    repository.collection.insert_many(
        reading("S01", 900.0 + index, moment, "WARNING") for index, moment in enumerate(times)
    )
    body = client.get(
        "/api/alerts", params={"from": times[1].isoformat(), "to": times[2].isoformat()}
    ).json()
    assert [item["value"] for item in body] == [902.0, 901.0]


# Validation


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/api/readings", {"sensor": "S99"}),
        ("/api/readings", {"from": "yesterday"}),
        ("/api/readings", {"from": "2025-02-01", "to": "2025-01-01"}),
        ("/api/readings", {"limit": 0}),
        ("/api/readings", {"limit": 1001}),
        ("/api/readings", {"unknown": "x"}),
        ("/api/alerts", {"level": "NORMAL"}),
        ("/api/alerts", {"limit": 0}),
        ("/api/alerts", {"unknown": "x"}),
    ],
)
def test_invalid_parameter_answers_422(client: TestClient, path: str, params: dict) -> None:
    assert client.get(path, params=params).status_code == 422


# Documentation


def test_docs_page_is_html(client: TestClient) -> None:
    response = client.get("/docs")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_openapi_lists_the_endpoints_and_from_parameter(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for path in ("/api/health", "/api/readings", "/api/readings/latest", "/api/alerts"):
        assert path in paths
    for path in ("/api/readings", "/api/alerts"):
        names = [parameter["name"] for parameter in paths[path]["get"]["parameters"]]
        assert "from" in names
        assert "from_" not in names


# Settings and database name


def test_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONGO_URI", "mongodb://example:27017/other")
    monkeypatch.setenv("JWT_SECRET", "signing-key")
    monkeypatch.setenv("ADMIN_USER", "boss")
    monkeypatch.setenv("ADMIN_PASSWORD", "hunter2")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert isinstance(settings, Settings)
        assert settings.mongo_uri == "mongodb://example:27017/other"
        assert settings.admin_user == "boss"
        assert settings.jwt_secret.get_secret_value() == "signing-key"
        assert settings.admin_password.get_secret_value() == "hunter2"
        assert "signing-key" not in repr(settings)
        assert "hunter2" not in repr(settings)
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("mongodb://localhost:27017/telemetry", "telemetry"),
        ("mongodb://localhost:27017/other", "other"),
        ("mongodb://localhost:27017/", "telemetry"),
        ("mongodb://localhost:27017", "telemetry"),
        ("mongodb://user:pass@host:27017/factory?authSource=admin", "factory"),
    ],
)
def test_database_name(uri: str, expected: str) -> None:
    assert database_name(uri) == expected
