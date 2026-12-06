"""Property-based tests for the part counter (S05) of the simulator engine."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from shared.sensors import Status
from shared.parameters import Parameters, load, replace
from shared.transitions import ALLOWED
from simulator.engine import State, step

STEPS = 300
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
CYCLE = timedelta(seconds=1.5)
REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")

_weight = st.one_of(
    st.just(0.0),
    st.just(1.0),
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)


@st.composite
def generated_parameters(draw) -> Parameters:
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


parameter_sets = st.one_of(st.just(REPOSITORY), generated_parameters())
seeds = st.integers(min_value=0, max_value=2**32 - 1)


def run(parameters: Parameters, seed: int) -> list[tuple[int, str]]:
    """Return the counter and status of S05 and S04 for each of the steps."""
    generator = random.Random(seed)
    state = State.initial(parameters)
    results = []
    for index in range(STEPS):
        readings = step(state, generator, parameters, START + index * CYCLE)
        values = {reading.identifier: reading.value for reading in readings}
        results.append((values["S05"], values["S04"]))
    return results


@settings(max_examples=100, deadline=None)
@given(parameter_sets, seeds)
def test_counter_is_a_non_negative_integer_that_never_decreases(parameters, seed):
    """S05 is a non-negative int and never lower than in the previous step."""
    previous = 0
    for counter, _ in run(parameters, seed):
        assert isinstance(counter, int) and not isinstance(counter, bool)
        assert counter >= previous
        previous = counter


@settings(max_examples=100, deadline=None)
@given(parameter_sets, seeds)
def test_counter_only_increases_while_running(parameters, seed):
    """S05 stays the same in a step whose reported status is not RUNNING."""
    previous = State.initial(REPOSITORY).counter
    for counter, status in run(parameters, seed):
        if status != Status.RUNNING.value:
            assert counter == previous
        previous = counter


@settings(max_examples=100, deadline=None)
@given(parameter_sets, seeds)
def test_counter_increases_by_at_most_one_per_step(parameters, seed):
    """S05 grows by 0 or 1 in each step."""
    previous = State.initial(REPOSITORY).counter
    for counter, _ in run(parameters, seed):
        assert 0 <= counter - previous <= 1
        previous = counter
