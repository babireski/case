"""Property-based tests for the transitions section of shared.parameters."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shared.sensors import Status
from shared.parameters import load, replace, serialize
from shared.parameters import validate as validate_parameters
from shared.transitions import ALLOWED, Table

REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
STATUSES = list(Status)


def validate(data) -> Table:
    """Validate a transitions section inside the repository parameters and return its table."""
    return replace(REPOSITORY, "transitions", data).transitions


@st.composite
def _row(draw, status: Status) -> dict[str, float]:
    """A valid row: weights for the status and its allowed targets, summing to 1."""
    targets = (status, *ALLOWED[status])
    edge = draw(st.sampled_from(["random", "random", "stay", "leave"]))
    if edge == "stay":
        weights = [1.0] + [0.0] * (len(targets) - 1)
    elif edge == "leave":
        # Zero probability of staying; the remaining weight is split among targets.
        rest = draw(
            st.lists(
                st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
                min_size=len(targets) - 1,
                max_size=len(targets) - 1,
            ).filter(lambda values: sum(values) > 1e-3)
        )
        weights = [0.0, *rest]
    else:
        weights = draw(
            st.lists(
                st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
                min_size=len(targets),
                max_size=len(targets),
            ).filter(lambda values: sum(values) > 1e-3)
        )
    total = sum(weights)
    return {target.value: weight / total for target, weight in zip(targets, weights)}


@st.composite
def full_tables(draw) -> dict[str, dict[str, float]]:
    """Valid JSON-shaped tables where every permitted target is present."""
    return {status.value: draw(_row(status)) for status in STATUSES}


@st.composite
def valid_tables(draw) -> dict[str, dict[str, float]]:
    """Valid tables where zero-valued targets are sometimes omitted."""
    table = draw(full_tables())
    for row in table.values():
        for key in [key for key, value in row.items() if value == 0.0]:
            if draw(st.booleans()):
                del row[key]
    return table


_status_names = st.sampled_from([status.value for status in STATUSES])
_unknown_names = st.text(max_size=12).filter(lambda text: text not in {s.value for s in Status})


@settings(max_examples=200)
@given(valid_tables())
def test_valid_table_is_accepted_and_round_trips(data):
    """A table that follows the rules is accepted and survives serialize/JSON/validate."""
    snapshot = copy.deepcopy(data)
    table = validate(data)
    assert data == snapshot
    for status in STATUSES:
        assert set(table[status]) == {status, *ALLOWED[status]}
    parameters = replace(REPOSITORY, "transitions", data)
    reloaded = validate_parameters(json.loads(json.dumps(serialize(parameters))))
    assert reloaded == parameters
    assert reloaded.transitions == table


@settings(max_examples=200)
@given(full_tables(), _unknown_names)
def test_unknown_status_row_is_rejected(data, name):
    """An extra row with an unknown status name raises ValueError."""
    data[name] = {name: 1.0}
    with pytest.raises(ValueError):
        validate(data)


@settings(max_examples=200)
@given(full_tables(), _status_names, _unknown_names, st.floats(0.0, 1.0))
def test_unknown_status_target_is_rejected(data, status, name, value):
    """A row containing an unknown target name raises ValueError."""
    data[status][name] = value
    with pytest.raises(ValueError):
        validate(data)


@settings(max_examples=200)
@given(st.data(), full_tables(), st.sampled_from(STATUSES), st.booleans())
def test_disallowed_target_is_rejected(draw, data, status, positive):
    """A target outside the status itself and ALLOWED raises ValueError, even with 0."""
    forbidden = [s for s in STATUSES if s != status and s not in ALLOWED[status]]
    target = draw.draw(st.sampled_from(forbidden))
    value = draw.draw(st.floats(0.001, 1.0)) if positive else 0.0
    data[status.value][target.value] = value
    with pytest.raises(ValueError):
        validate(data)


_bad_values = st.one_of(
    st.floats(max_value=-1e-9, allow_nan=False, allow_infinity=False),
    st.floats(min_value=1.000001, allow_nan=False, allow_infinity=False),
    st.sampled_from([float("nan"), float("inf"), float("-inf"), True, False, "0.5", None]),
)


@settings(max_examples=200)
@given(st.data(), full_tables(), st.sampled_from(STATUSES), _bad_values)
def test_invalid_value_is_rejected(draw, data, status, bad):
    """A value outside [0, 1], non-finite, boolean or non-numeric raises ValueError."""
    target = draw.draw(st.sampled_from([status, *ALLOWED[status]]))
    data[status.value][target.value] = bad
    with pytest.raises(ValueError):
        validate(data)


@settings(max_examples=200)
@given(
    full_tables(),
    st.sampled_from(STATUSES),
    st.one_of(st.floats(0.5, 0.99), st.floats(1.01, 1.5)),
)
def test_row_sum_not_one_is_rejected(data, status, factor):
    """A row whose sum differs from 1 by more than the tolerance raises ValueError."""
    data[status.value] = {key: value * factor for key, value in data[status.value].items()}
    with pytest.raises(ValueError):
        validate(data)


@settings(max_examples=200)
@given(full_tables(), st.sampled_from(STATUSES))
def test_missing_row_is_rejected(data, status):
    """A table without a row for one of the statuses raises ValueError."""
    del data[status.value]
    with pytest.raises(ValueError):
        validate(data)
