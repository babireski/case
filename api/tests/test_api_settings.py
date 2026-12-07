"""Example tests of the simulation settings endpoints."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import mongomock
import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from api.authentication import get_clock, get_current_user
from api.config import Settings, get_settings
from api.db import PARAMETERS_ID, SETTINGS_COLLECTION, SettingsRepository, get_settings_repository
from api.main import create_app
from shared.parameters import SCHEMA, SECTIONS

PARAMETERS_FILE = Path(__file__).resolve().parents[2] / "config" / "parameters.json"
NOW = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
LATER = NOW + timedelta(minutes=5)
SMOOTHING = {"follow": 0.2, "rest": 0.03, "noise": 0.4}


class Clock:
    """Controllable replacement of the current time."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class DownRepository:
    """Repository whose every operation fails as if MongoDB were unreachable."""

    def _fail(self, *arguments: Any) -> Any:
        raise ServerSelectionTimeoutError("MongoDB is down")

    find = seed = set_section = _fail


@pytest.fixture
def defaults() -> dict[str, Any]:
    """The content of the parameters file."""
    return json.loads(PARAMETERS_FILE.read_text(encoding="utf-8"))


@pytest.fixture
def parameters_file(tmp_path: Path) -> Path:
    """A temporary copy of config/parameters.json, used as the seed and reset source."""
    copy = tmp_path / "parameters.json"
    shutil.copy(PARAMETERS_FILE, copy)
    return copy


@pytest.fixture
def repository() -> SettingsRepository:
    return SettingsRepository(mongomock.MongoClient(tz_aware=True)["telemetry"])


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_app(repository: Any, parameters_file: Path, clock: Clock, authenticated: bool = True):
    app = create_app()
    settings = Settings(parameters_file=str(parameters_file))
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_settings_repository] = lambda: repository
    if authenticated:
        app.dependency_overrides[get_current_user] = lambda: "test"
    return app


@pytest.fixture
def client(repository: SettingsRepository, parameters_file: Path, clock: Clock) -> TestClient:
    return TestClient(make_app(repository, parameters_file, clock))


def stored(repository: SettingsRepository) -> dict[str, Any]:
    document = repository.find()
    assert document is not None
    return document


def test_get_without_document_seeds_from_file(
    client: TestClient, repository: SettingsRepository, defaults: dict[str, Any]
) -> None:
    assert repository.find() is None
    response = client.get("/api/settings")
    assert response.status_code == 200
    body = response.json()
    assert list(body["parameters"]) == list(SECTIONS)
    assert body["parameters"]["smoothing"] == defaults["smoothing"]
    assert body["parameters"]["rotation"]["band"] == defaults["rotation"]["band"]
    assert datetime.fromisoformat(body["updated_at"]) == NOW
    document = stored(repository)
    assert document["_id"] == PARAMETERS_ID
    assert document["parameters"]["smoothing"] == defaults["smoothing"]
    assert repository.collection.name == SETTINGS_COLLECTION


def test_get_with_document_does_not_overwrite_it(
    client: TestClient, repository: SettingsRepository, clock: Clock
) -> None:
    client.get("/api/settings")
    clock.now = LATER
    assert client.put("/api/settings/smoothing", json=SMOOTHING).status_code == 200
    clock.now = LATER + timedelta(hours=1)
    body = client.get("/api/settings").json()
    assert body["parameters"]["smoothing"] == SMOOTHING
    assert datetime.fromisoformat(body["updated_at"]) == LATER


def test_get_each_section(client: TestClient, defaults: dict[str, Any]) -> None:
    for section in SECTIONS:
        response = client.get(f"/api/settings/{section}")
        assert response.status_code == 200
        body = response.json()
        assert body["section"] == section
        assert body["data"] == defaults[section]
        assert datetime.fromisoformat(body["updated_at"]) == NOW


def test_put_valid_replaces_only_that_section(
    client: TestClient, repository: SettingsRepository, clock: Clock, defaults: dict[str, Any]
) -> None:
    client.get("/api/settings")
    clock.now = LATER
    response = client.put("/api/settings/smoothing", json=SMOOTHING)
    assert response.status_code == 200
    body = response.json()
    assert body["section"] == "smoothing"
    assert body["data"] == SMOOTHING
    assert datetime.fromisoformat(body["updated_at"]) == LATER
    document = stored(repository)
    assert document["parameters"]["smoothing"] == SMOOTHING
    for section in SECTIONS:
        if section != "smoothing":
            assert client.get(f"/api/settings/{section}").json()["data"] == defaults[section]


def test_put_invalid_returns_422_with_field_path(
    client: TestClient, repository: SettingsRepository, defaults: dict[str, Any]
) -> None:
    response = client.put("/api/settings/smoothing", json={**SMOOTHING, "follow": 5})
    assert response.status_code == 422
    assert "smoothing.follow" in response.json()["detail"]
    assert stored(repository)["parameters"]["smoothing"] == defaults["smoothing"]


def test_put_invalid_nested_field_names_its_path(client: TestClient) -> None:
    data = {"RUNNING": {"RUNNING": 0.5, "IDLE": 0.1, "FAILURE": 0.1}}
    response = client.put("/api/settings/transitions", json=data)
    assert response.status_code == 422
    assert "transitions" in response.json()["detail"]


def test_unknown_section_returns_404(client: TestClient) -> None:
    assert client.get("/api/settings/unknown").status_code == 404
    assert client.put("/api/settings/unknown", json={}).status_code == 404
    assert client.post("/api/settings/unknown/reset").status_code == 404


def test_reset_rewrites_only_that_section(
    client: TestClient, repository: SettingsRepository, clock: Clock, defaults: dict[str, Any]
) -> None:
    other = {"pressure": 101.0, "humidity": 61.0}
    assert client.put("/api/settings/smoothing", json=SMOOTHING).status_code == 200
    assert client.put("/api/settings/rest", json=other).status_code == 200
    clock.now = LATER
    response = client.post("/api/settings/smoothing/reset")
    assert response.status_code == 200
    body = response.json()
    assert body["section"] == "smoothing"
    assert body["data"] == defaults["smoothing"]
    assert datetime.fromisoformat(body["updated_at"]) == LATER
    parameters = stored(repository)["parameters"]
    assert parameters["smoothing"] == defaults["smoothing"]
    assert parameters["rest"] == other


def test_reset_reads_the_given_parameters_file(
    client: TestClient, parameters_file: Path, defaults: dict[str, Any]
) -> None:
    client.get("/api/settings")
    edited = {**defaults, "smoothing": SMOOTHING}
    parameters_file.write_text(json.dumps(edited), encoding="utf-8")
    response = client.post("/api/settings/smoothing/reset")
    assert response.json()["data"] == SMOOTHING


def test_schema_lists_every_section_and_field(client: TestClient, defaults: dict[str, Any]) -> None:
    response = client.get("/api/settings/schema")
    assert response.status_code == 200
    schema = response.json()
    assert list(schema) == list(SECTIONS)
    assert schema == SCHEMA

    def check(fields: dict[str, Any], data: Any, path: str) -> None:
        assert isinstance(data, dict), path
        for name, value in data.items():
            assert name in fields, f"{path}.{name}"
            node = fields[name]
            if "fields" in node:
                check(node["fields"], value, f"{path}.{name}")
            else:
                assert node["label"] and "minimum" in node and "maximum" in node

    for section in SECTIONS:
        check(schema[section]["fields"], defaults[section], section)


def test_schema_does_not_need_the_database(parameters_file: Path, clock: Clock) -> None:
    client = TestClient(make_app(DownRepository(), parameters_file, clock))
    assert client.get("/api/settings/schema").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/settings"),
        ("get", "/api/settings/schema"),
        ("get", "/api/settings/smoothing"),
        ("put", "/api/settings/smoothing"),
        ("post", "/api/settings/smoothing/reset"),
    ],
)
def test_requests_without_token_return_401(
    repository: SettingsRepository, parameters_file: Path, clock: Clock, method: str, path: str
) -> None:
    client = TestClient(make_app(repository, parameters_file, clock, authenticated=False))
    response = getattr(client, method)(path)
    assert response.status_code == 401
    assert repository.find() is None


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/settings"),
        ("get", "/api/settings/smoothing"),
        ("put", "/api/settings/smoothing"),
        ("post", "/api/settings/smoothing/reset"),
    ],
)
def test_database_down_returns_503(
    parameters_file: Path, clock: Clock, method: str, path: str
) -> None:
    client = TestClient(make_app(DownRepository(), parameters_file, clock))
    kwargs = {"json": SMOOTHING} if method == "put" else {}
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 503
    assert response.json() == {"detail": "Banco de dados indisponível"}
