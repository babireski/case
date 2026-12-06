"""Property-based tests for the shape of the documents built from engine readings."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shared.alerts import classify
from shared.sensors import SENSORS, Status
from shared.parameters import Parameters, load, replace
from shared.transitions import ALLOWED
from simulator.engine import AXES, State, step

REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
DOCUMENT_KEYS = {"identifier", "value", "timestamp", "level"}

_weight = st.one_of(
    st.just(0.0),
    st.just(1.0),
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)


@st.composite
def parameter_sets(draw) -> Parameters:
    """Build a valid table: random non-negative weights per row, normalized to 1."""
    data: dict[str, dict[str, float]] = {}
    for status in Status:
        targets = (status, *ALLOWED[status])
        weights = [draw(_weight) for _ in targets]
        total = sum(weights)
        if total == 0.0:
            weights = [1.0] + [0.0] * (len(targets) - 1)
            total = 1.0
        data[status.value] = {
            target.value: weight / total for target, weight in zip(targets, weights)
        }
    return replace(REPOSITORY, "transitions", data)


# Leave room after the start so that adding the steps never overflows datetime.
_start_times = st.datetimes(
    min_value=datetime(2000, 1, 1),
    max_value=datetime(2100, 1, 1),
    timezones=st.just(timezone.utc),
)


def _check_value(datatype: str, value) -> None:
    if datatype == "float":
        assert isinstance(value, float) and not isinstance(value, bool)
    elif datatype == "int":
        assert isinstance(value, int) and not isinstance(value, bool)
    elif datatype == "float_list":
        assert isinstance(value, list)
        assert len(value) == AXES
        assert all(isinstance(axis, float) and not isinstance(axis, bool) for axis in value)
    elif datatype == "str":
        assert isinstance(value, str)
        Status(value)
    elif datatype == "bool":
        assert isinstance(value, bool)
    else:
        raise AssertionError(f"Unknown datatype: {datatype}")


def _check_cycles(parameters, seed, start, steps) -> None:
    generator = random.Random(seed)
    state = State.initial(parameters)
    for cycle in range(steps):
        now = start + timedelta(seconds=cycle)
        readings = step(state, generator, parameters, now)
        assert len(readings) == len(SENSORS)
        identifiers = [reading.identifier for reading in readings]
        assert len(set(identifiers)) == len(identifiers)
        assert set(identifiers) == set(SENSORS)
        for reading in readings:
            document = reading.to_document()
            assert set(document) == DOCUMENT_KEYS
            identifier = document["identifier"]
            assert identifier in SENSORS
            _check_value(SENSORS[identifier].datatype, document["value"])
            timestamp = document["timestamp"]
            assert timestamp == now
            assert timestamp.tzinfo is not None
            assert timestamp.utcoffset() == timedelta(0)
            assert isinstance(document["level"], str)
            assert document["level"] == classify(identifier, document["value"]).value


@settings(max_examples=100, deadline=None)
@given(
    parameter_sets(),
    st.integers(min_value=0, max_value=2**32 - 1),
    _start_times,
    st.integers(min_value=1, max_value=200),
)
def test_documents_have_the_expected_shape(parameters, seed, start, steps):
    """Every document has a known identifier, a typed value, a UTC timestamp and its level."""
    _check_cycles(parameters, seed, start, steps)


@settings(max_examples=100, deadline=None)
@given(
    st.integers(min_value=0, max_value=2**32 - 1),
    _start_times,
    st.integers(min_value=1, max_value=200),
)
def test_documents_have_the_expected_shape_with_configured_table(seed, start, steps):
    """The shape also holds with the parameters shipped in the configuration."""
    _check_cycles(REPOSITORY, seed, start, steps)


def test_step_rejects_naive_datetime():
    """A timestamp without timezone is refused."""
    with pytest.raises(ValueError):
        step(State.initial(REPOSITORY), random.Random(0), REPOSITORY, datetime(2024, 1, 1))
