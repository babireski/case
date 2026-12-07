"""Example tests of the administrator login and of the token check on protected endpoints."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from api.authentication import get_clock
from api.config import DEFAULT_JWT_SECRET, Settings, get_settings
from api.db import get_readings_repository
from api.main import create_app

USER = "boss"
PASSWORD = "correct horse battery staple"
SECRET = "test-signing-key-with-more-than-32-bytes"
OTHER_SECRET = "another-signing-key-with-more-than-32-bytes"
TOKEN_MINUTES = 15
NOW = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)

INVALID_CREDENTIALS = "Credenciais inválidas"
INVALID_TOKEN = "Token ausente ou inválido"
EXPIRED_TOKEN = "Token expirado"

PROTECTED_PATHS = [
    "/api/readings",
    "/api/readings/latest",
    "/api/readings/aggregate?sensor=S01",
    "/api/alerts",
]


class StubRepository:
    """Repository that answers every query with no data."""

    def ping(self) -> None:
        return None

    def find(self, *arguments: Any) -> list[dict[str, Any]]:
        return []

    alerts = latest = aggregate = find


class Clock:
    """Controllable replacement of the current time."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def settings() -> Settings:
    return Settings(
        admin_user=USER,
        admin_password=SecretStr(PASSWORD),
        jwt_secret=SecretStr(SECRET),
        token_minutes=TOKEN_MINUTES,
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def client(settings: Settings, clock: Clock) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_readings_repository] = lambda: StubRepository()
    return TestClient(app)


def login(client: TestClient, username: str = USER, password: str = PASSWORD) -> Any:
    return client.post(
        "/api/authentication/login", json={"username": username, "password": password}
    )


def make_token(claims: dict[str, Any], secret: str = SECRET, algorithm: str = "HS256") -> str:
    return jwt.encode(claims, secret, algorithm=algorithm)


def valid_claims(expires_in: timedelta = timedelta(minutes=TOKEN_MINUTES)) -> dict[str, Any]:
    return {
        "sub": USER,
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + expires_in).timestamp()),
    }


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# Login


def test_valid_login_returns_a_token(client: TestClient) -> None:
    response = login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == TOKEN_MINUTES * 60
    claims = jwt.decode(
        body["access_token"], SECRET, algorithms=["HS256"], options={"verify_exp": False}
    )
    assert claims["sub"] == USER
    assert claims["iat"] == int(NOW.timestamp())
    assert claims["exp"] == claims["iat"] + TOKEN_MINUTES * 60


def test_token_from_login_opens_protected_endpoints(client: TestClient) -> None:
    token = login(client).json()["access_token"]
    assert client.get("/api/readings", headers=bearer(token)).status_code == 200


@pytest.mark.parametrize(
    ("username", "password"),
    [("intruder", PASSWORD), (USER, "wrong"), ("intruder", "wrong")],
)
def test_invalid_credentials_answer_401(client: TestClient, username: str, password: str) -> None:
    response = login(client, username, password)
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_CREDENTIALS}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "payload",
    [
        {"username": USER},
        {"password": PASSWORD},
        {"username": USER, "password": PASSWORD, "extra": "x"},
        {"username": 1, "password": PASSWORD},
        [USER, PASSWORD],
    ],
)
def test_malformed_login_body_answers_422(client: TestClient, payload: Any) -> None:
    response = client.post("/api/authentication/login", json=payload)
    assert response.status_code == 422


# Protected endpoints


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_missing_token_answers_401(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_basic_scheme_answers_401(client: TestClient, path: str) -> None:
    response = client.get(path, headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN}


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_malformed_token_answers_401(client: TestClient, path: str) -> None:
    response = client.get(path, headers=bearer("not-a-jwt"))
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN}


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_token_signed_with_another_secret_answers_401(client: TestClient, path: str) -> None:
    token = make_token(valid_claims(), secret=OTHER_SECRET)
    response = client.get(path, headers=bearer(token))
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN}


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_unsigned_token_answers_401(client: TestClient, path: str) -> None:
    token = jwt.encode(valid_claims(), None, algorithm="none")
    response = client.get(path, headers=bearer(token))
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN}


@pytest.mark.parametrize("missing", ["exp", "sub"])
@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_token_without_required_claim_answers_401(
    client: TestClient, path: str, missing: str
) -> None:
    claims = valid_claims()
    del claims[missing]
    response = client.get(path, headers=bearer(make_token(claims)))
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_TOKEN}


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_expired_token_answers_401(client: TestClient, clock: Clock, path: str) -> None:
    token = make_token(valid_claims())
    assert client.get(path, headers=bearer(token)).status_code == 200
    clock.now = NOW + timedelta(minutes=TOKEN_MINUTES, seconds=1)
    response = client.get(path, headers=bearer(token))
    assert response.status_code == 401
    assert response.json() == {"detail": EXPIRED_TOKEN}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_valid_token_is_accepted(client: TestClient, path: str) -> None:
    response = client.get(path, headers=bearer(make_token(valid_claims())))
    assert response.status_code == 200
    assert response.json() == []


# Public endpoints and documentation


@pytest.mark.parametrize("path", ["/api/health", "/docs", "/openapi.json"])
def test_public_endpoints_need_no_token(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 200


def test_openapi_marks_only_protected_paths_as_secured(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for path in ("/api/readings", "/api/readings/latest", "/api/readings/aggregate", "/api/alerts"):
        assert {"HTTPBearer": []} in paths[path]["get"]["security"]
    assert "security" not in paths["/api/health"]["get"]
    assert "security" not in paths["/api/authentication/login"]["post"]


# Signing key strength


def test_default_secret_is_weak() -> None:
    assert Settings(jwt_secret=SecretStr(DEFAULT_JWT_SECRET)).has_weak_secret()


def test_short_secret_is_weak() -> None:
    assert Settings(jwt_secret=SecretStr("short")).has_weak_secret()


def test_long_random_secret_is_not_weak() -> None:
    assert not Settings(jwt_secret=SecretStr("q7Zp3vN9xT2mK8rW5yB1cL6dF4hJ0sGa")).has_weak_secret()


def test_startup_warns_about_a_weak_secret(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("JWT_SECRET", "short")
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="api.main"):
            with TestClient(create_app()):
                pass
    finally:
        get_settings.cache_clear()
    assert any(
        record.levelno == logging.WARNING and "JWT_SECRET" in record.getMessage()
        for record in caplog.records
    )


def test_startup_is_silent_with_a_strong_secret(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("JWT_SECRET", SECRET)
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="api.main"):
            with TestClient(create_app()):
                pass
    finally:
        get_settings.cache_clear()
    assert not any("JWT_SECRET" in record.getMessage() for record in caplog.records)
