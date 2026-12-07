"""Integration test of the whole stack with `docker compose`.

It starts an isolated compose project (own name, own volume, non-default host ports),
checks that the Simulator writes readings, stops MongoDB to see the API answer 503,
and starts it again to see the API recover. Run it with `make integration`.

Skipped unless INTEGRATION=1, so the regular test suite never starts containers.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("INTEGRATION") != "1", reason="set INTEGRATION=1 to run (make integration)"),
]

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "case-integration"
API_PORT = os.environ.get("INTEGRATION_API_PORT", "18000")
FRONTEND_PORT = os.environ.get("INTEGRATION_FRONTEND_PORT", "18080")
MONGO_PORT = os.environ.get("INTEGRATION_MONGO_PORT", "27018")
API = f"http://localhost:{API_PORT}"
UNAVAILABLE = "Banco de dados indisponível"
STARTUP_TIMEOUT = 240
RECOVERY_TIMEOUT = 90


def compose(*arguments: str) -> None:
    """Run `docker compose` against the dedicated project."""
    environment = {
        **os.environ,
        "API_PORT": API_PORT,
        "FRONTEND_PORT": FRONTEND_PORT,
        "MONGO_PORT": MONGO_PORT,
        "SCENARIO": "",
    }
    subprocess.run(
        ["docker", "compose", "-p", PROJECT, *arguments],
        cwd=ROOT,
        env=environment,
        check=True,
        timeout=900,
    )


def request(path: str, token: str | None = None, body: dict | None = None, base: str = API) -> tuple[int, dict | list | None]:
    """Send a request and return the status and the decoded JSON body (None when not JSON)."""
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    call = urllib.request.Request(base + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(call, timeout=15) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (urllib.error.URLError, OSError):
        return 0, None
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


def wait_for(condition, timeout: float, description: str):
    """Poll `condition` until it returns a truthy value, or fail after `timeout` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = condition()
        if result:
            return result
        time.sleep(1)
    pytest.fail(f"Timeout waiting for: {description}")


def login() -> str:
    """Log in as the development administrator and return the access token."""
    status, body = request(
        "/api/authentication/login", body={"username": "admin", "password": "admin"}
    )
    assert status == 200, body
    return body["access_token"]


def latest_timestamps(token: str) -> dict[str, str] | None:
    """Return the timestamp of the newest reading of each sensor, or None unless answered with 200."""
    status, body = request("/api/readings/latest", token)
    if status != 200 or not body:
        return None
    return {reading["identifier"]: reading["timestamp"] for reading in body}


@pytest.fixture(scope="module")
def stack():
    """Start the stack before the tests and remove it, with its own volume, afterwards."""
    compose("down", "-v", "--remove-orphans")
    try:
        compose("up", "-d", "--build")
        yield
    finally:
        compose("down", "-v", "--remove-orphans")


def test_outage_and_recovery(stack):
    wait_for(lambda: request("/api/health")[0] == 200, STARTUP_TIMEOUT, "API health")
    assert request("/api/health")[1] == {"api": "ok", "database": "ok"}
    # The dashboard is served and reaches the API through its proxy.
    wait_for(lambda: request("/", base=f"http://localhost:{FRONTEND_PORT}")[0] == 200, 60, "frontend")

    # The Simulator writes: readings appear and then keep being refreshed.
    token = login()
    first = wait_for(lambda: latest_timestamps(token), STARTUP_TIMEOUT, "first readings")
    wait_for(lambda: (latest_timestamps(token) or first) != first, 60, "newer readings")

    # Without MongoDB the data endpoints answer 503 and the API itself stays up.
    compose("stop", "mongo")
    status, body = wait_for(
        lambda: (lambda result: result if result[0] == 503 else None)(request("/api/readings/latest", token)),
        60,
        "503 after stopping MongoDB",
    )
    assert body == {"detail": UNAVAILABLE}
    assert request("/api/health") == (200, {"api": "ok", "database": "unavailable"})

    # With MongoDB back, the API recovers by itself and the Simulator writes again.
    compose("start", "mongo")
    wait_for(lambda: request("/api/health")[1] == {"api": "ok", "database": "ok"}, RECOVERY_TIMEOUT, "health recovery")
    before = wait_for(lambda: latest_timestamps(token), RECOVERY_TIMEOUT, "200 after restarting MongoDB")
    wait_for(lambda: (latest_timestamps(token) or before) != before, RECOVERY_TIMEOUT, "new readings after recovery")
