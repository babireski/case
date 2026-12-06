"""Property-based tests for simulator.transitions with generated valid tables."""

from __future__ import annotations

import random
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from shared.sensors import Status
from shared.parameters import load, replace, serialize_transitions, validate_transitions
from shared.transitions import ALLOWED, Table, allowed
from simulator.transitions import INITIAL, transition

STEPS = 200
REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")

_weight = st.one_of(
    st.just(0.0),
    st.just(1.0),
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)


@st.composite
def tables(draw) -> Table:
    """Build a valid table: random non-negative weights per row, normalized to 1."""
    data: dict[str, dict[str, float]] = {}
    for status in Status:
        targets = (status, *ALLOWED[status])
        weights = [draw(_weight) for _ in targets]
        total = sum(weights)
        if total == 0.0:
            # Always stay is the fallback for an all-zero row.
            weights = [1.0] + [0.0] * (len(targets) - 1)
            total = 1.0
        data[status.value] = {
            target.value: weight / total for target, weight in zip(targets, weights)
        }
    return replace(REPOSITORY, "transitions", data).transitions


_statuses = st.sampled_from(list(Status))
_as_text = st.booleans()


def _maybe_text(status: Status, as_text: bool) -> Status | str:
    return status.value if as_text else status


@settings(max_examples=200)
@given(tables(), st.integers(min_value=0, max_value=2**32 - 1))
def test_consecutive_statuses_are_equal_or_allowed(table, seed):
    """Every step either keeps the status or makes an allowed move."""
    generator = random.Random(seed)
    current = INITIAL
    for _ in range(STEPS):
        following = transition(current, generator, table)
        assert isinstance(following, Status)
        assert following == current or allowed(current, following)
        current = following


@settings(max_examples=200)
@given(
    tables(),
    st.integers(min_value=0, max_value=2**32 - 1),
    _statuses,
    _statuses,
    _as_text,
    _as_text,
)
def test_forced_transition_applies_only_when_allowed(
    table, seed, current, forced, current_as_text, forced_as_text
):
    """A forced status is returned if allowed, otherwise the current one is kept."""
    result = transition(
        _maybe_text(current, current_as_text),
        random.Random(seed),
        table,
        forced=_maybe_text(forced, forced_as_text),
    )
    assert result == (forced if allowed(current, forced) else current)


@settings(max_examples=200)
@given(tables(), st.integers(min_value=0, max_value=2**32 - 1))
def test_zero_probability_targets_are_never_drawn(table, seed):
    """A target with probability 0 in the table never follows its row's status."""
    generator = random.Random(seed)
    current = INITIAL
    for _ in range(STEPS):
        following = transition(current, generator, table)
        assert table[current][following] > 0.0
        current = following


@settings(max_examples=50)
@given(tables())
def test_generated_tables_survive_serialization(table):
    """Generated tables are valid and round-trip through serialize and validate."""
    assert validate_transitions(serialize_transitions(table)) == table
