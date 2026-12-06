"""Property tests: invalid query parameters are answered with 422 before the database is used."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from api.db import get_readings_repository
from api.authentication import get_current_user
from api.main import create_app
from api.schemas import AlertsQuery, PeriodQuery, ReadingsQuery
from shared.sensors import SENSORS

PBT = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)

KNOWN_PARAMETERS = {"sensor", "level", "from", "from_", "to", "limit"}
SENSOR_IDENTIFIERS = tuple(SENSORS)


class StubRepository:
    """Records calls and returns no documents. In strict mode any call fails the test."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.strict = True

    def _record(self, name: str) -> list[dict[str, Any]]:
        self.calls.append(name)
        if self.strict:
            raise AssertionError(f"repository.{name} called with invalid parameters")
        return []

    def find(self, *args: Any) -> list[dict[str, Any]]:
        return self._record("find")

    def alerts(self, *args: Any) -> list[dict[str, Any]]:
        return self._record("alerts")

    def latest(self) -> list[dict[str, Any]]:
        return self._record("latest")


stub = StubRepository()
app = create_app()
app.dependency_overrides[get_readings_repository] = lambda: stub
app.dependency_overrides[get_current_user] = lambda: "test"
client = TestClient(app)

# Text that can travel in a URL: no surrogates and no NUL.
url_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    max_size=30,
)

offsets = st.integers(min_value=-14 * 60, max_value=14 * 60).map(
    lambda minutes: timezone(timedelta(minutes=minutes))
)
moments = st.datetimes(
    min_value=datetime(2000, 1, 1),
    max_value=datetime(2100, 1, 1),
    timezones=offsets,
)


def _get(path: str, params: dict[str, Any], *, strict: bool = True) -> int:
    stub.calls.clear()
    stub.strict = strict
    return client.get(path, params=params).status_code


def _assert_rejected(path: str, params: dict[str, Any]) -> None:
    status = _get(path, params)
    assert status == 422, (path, params, status)
    assert stub.calls == []


def _is_invalid(model: type[PeriodQuery], params: dict[str, Any]) -> bool:
    try:
        model.model_validate(params)
    except ValidationError:
        return True
    return False


@PBT
@given(sensor=url_text.filter(lambda text: text not in SENSOR_IDENTIFIERS))
def test_unknown_sensor_is_rejected(sensor: str) -> None:
    _assert_rejected("/api/readings", {"sensor": sensor})


@PBT
@given(level=url_text.filter(lambda text: text not in {"WARNING", "CRITICAL"}))
def test_invalid_level_is_rejected(level: str) -> None:
    _assert_rejected("/api/alerts", {"level": level})


@PBT
@given(
    path=st.sampled_from(["/api/readings", "/api/alerts"]),
    name=st.sampled_from(["from", "to"]),
    text=url_text,
)
def test_non_iso_date_is_rejected(path: str, name: str, text: str) -> None:
    assume(_is_invalid(ReadingsQuery, {name: text}))
    _assert_rejected(path, {name: text})


@PBT
@given(
    path=st.sampled_from(["/api/readings", "/api/alerts"]),
    name=st.sampled_from(["from", "to"]),
    number=st.one_of(st.integers(min_value=0, max_value=4_000_000_000), st.floats(0, 4e9)),
)
def test_numeric_timestamp_is_rejected(path: str, name: str, number: float) -> None:
    _assert_rejected(path, {name: str(number)})


@PBT
@given(
    path=st.sampled_from(["/api/readings", "/api/alerts"]),
    first=moments,
    second=moments,
)
def test_period_with_from_after_to_is_rejected(
    path: str, first: datetime, second: datetime
) -> None:
    assume(first > second)
    _assert_rejected(path, {"from": first.isoformat(), "to": second.isoformat()})


@PBT
@given(
    path=st.sampled_from(["/api/readings", "/api/alerts"]),
    limit=st.one_of(
        st.integers(max_value=0),
        st.integers(min_value=1001),
    ),
)
def test_limit_outside_range_is_rejected(path: str, limit: int) -> None:
    _assert_rejected(path, {"limit": limit})


@PBT
@given(path=st.sampled_from(["/api/readings", "/api/alerts"]), text=url_text)
def test_non_integer_limit_is_rejected(path: str, text: str) -> None:
    assume(_is_invalid(PeriodQuery, {"limit": text}))
    _assert_rejected(path, {"limit": text})


@PBT
@given(
    path=st.sampled_from(["/api/readings", "/api/alerts"]),
    name=url_text.filter(lambda text: text != "" and text not in KNOWN_PARAMETERS),
    value=url_text,
)
def test_unknown_parameter_is_rejected(path: str, name: str, value: str) -> None:
    _assert_rejected(path, {name: value})


@PBT
@given(
    path=st.sampled_from(["/api/readings", "/api/alerts"]),
    name=st.sampled_from(["sensor", "level"]),
    value=st.sampled_from([*SENSOR_IDENTIFIERS, "WARNING", "CRITICAL"]),
)
def test_parameter_of_the_other_endpoint_is_rejected(path: str, name: str, value: str) -> None:
    applies = (path, name) in {("/api/readings", "sensor"), ("/api/alerts", "level")}
    assume(not applies)
    _assert_rejected(path, {name: value})


@PBT
@given(
    sensor=st.one_of(st.none(), st.sampled_from(SENSOR_IDENTIFIERS)),
    level=st.one_of(st.none(), st.sampled_from(["WARNING", "CRITICAL"])),
    first=st.one_of(st.none(), moments),
    second=st.one_of(st.none(), moments),
    limit=st.one_of(st.none(), st.integers(min_value=1, max_value=1000)),
)
def test_valid_parameters_are_accepted(
    sensor: str | None,
    level: str | None,
    first: datetime | None,
    second: datetime | None,
    limit: int | None,
) -> None:
    start, end = first, second
    if start is not None and end is not None and start > end:
        start, end = end, start
    period: dict[str, Any] = {}
    if start is not None:
        period["from"] = start.isoformat()
    if end is not None:
        period["to"] = end.isoformat()
    if limit is not None:
        period["limit"] = limit

    readings = dict(period, **({"sensor": sensor} if sensor else {}))
    alerts = dict(period, **({"level": level} if level else {}))
    assert not _is_invalid(ReadingsQuery, readings)
    assert not _is_invalid(AlertsQuery, alerts)

    assert _get("/api/readings", readings, strict=False) == 200
    assert stub.calls == ["find"]
    assert _get("/api/alerts", alerts, strict=False) == 200
    assert stub.calls == ["alerts"]
