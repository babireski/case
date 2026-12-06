"""Property-based tests for shared.alerts.classify against a reference model."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shared.alerts import Level, classify
from shared.sensors import SENSORS, Status


def reference(identifier: str, value) -> Level:
    """Independent threshold table, written literally (does not use RULES)."""
    if identifier == "S01":
        return Level.WARNING if value > 850.0 else Level.NORMAL
    if identifier == "S02":
        return Level.CRITICAL if value > 200.0 else Level.NORMAL
    if identifier == "S04":
        return Level.WARNING if value == "FAILURE" else Level.NORMAL
    if identifier == "S06":
        return Level.CRITICAL if value is False else Level.NORMAL
    if identifier == "S09":
        return Level.WARNING if value > 3200 else Level.NORMAL
    if identifier == "S10":
        return Level.WARNING if value < 15.0 else Level.NORMAL
    return Level.NORMAL


def _floats(identifier: str, edges: list[float]) -> st.SearchStrategy[float]:
    """Floats within the sensor range, biased toward the given boundary values."""
    spec = SENSORS[identifier]
    low, high = float(spec.minimum), float(spec.maximum)
    return st.one_of(
        st.floats(min_value=low, max_value=high, allow_nan=False, allow_infinity=False),
        st.sampled_from(edges),
    )


_vibration = st.lists(
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    min_size=3,
    max_size=3,
)

_status = st.one_of(st.sampled_from(list(Status)), st.sampled_from([s.value for s in Status]))

_rotation = st.one_of(
    st.integers(min_value=0, max_value=3600),
    st.sampled_from([3199, 3200, 3201]),
)

_VALUES: dict[str, st.SearchStrategy] = {
    "S01": _floats("S01", [849.9, 850.0, 850.1]),
    "S02": _floats("S02", [199.9, 200.0, 200.1]),
    "S03": _vibration,
    "S04": _status,
    "S05": st.integers(min_value=0, max_value=10**9),
    "S06": st.booleans(),
    "S07": _floats("S07", [10.0, 150.0]),
    "S08": _floats("S08", [30.0, 90.0]),
    "S09": _rotation,
    "S10": _floats("S10", [14.9, 15.0, 15.1]),
}

readings = st.sampled_from(sorted(SENSORS)).flatmap(
    lambda identifier: st.tuples(st.just(identifier), _VALUES[identifier])
)


@settings(max_examples=300)
@given(readings)
def test_classify_matches_reference_model(reading):
    """classify returns the same level as the reference threshold table."""
    identifier, value = reading
    assert classify(identifier, value) == reference(identifier, value)


@settings(max_examples=100)
@given(st.text().filter(lambda text: text not in SENSORS))
def test_classify_rejects_unknown_identifier(identifier):
    """Identifiers outside the sensor catalog raise ValueError."""
    with pytest.raises(ValueError):
        classify(identifier, 0.0)
