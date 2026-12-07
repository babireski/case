"""Property-based tests for the bounded random walk of simulator.engine."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from shared.parameters import Parameters, load, replace
from shared.sensors import SENSORS, Status
from shared.transitions import ALLOWED
from simulator.engine import State, step

STEPS = 300
TOLERANCE = 1e-9
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
CYCLE = timedelta(seconds=1.5)
REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")

# Scalar sensors that follow a bounded random walk.
WALKING = ("S01", "S02", "S07", "S08", "S09", "S10")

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


def _run(parameters: Parameters, seed: int) -> list[dict[str, object]]:
    """Run STEPS cycles from the initial state and return the values per cycle."""
    generator = random.Random(seed)
    state = State.initial(parameters)
    history = [
        {reading.identifier: reading.value for reading in step(state, generator, parameters, START)}
    ]
    for index in range(1, STEPS):
        readings = step(state, generator, parameters, START + CYCLE * index)
        history.append({reading.identifier: reading.value for reading in readings})
    return history


def _check_walk(parameters: Parameters, history: list[dict[str, object]]) -> None:
    for index, values in enumerate(history):
        for identifier in WALKING:
            specification = SENSORS[identifier]
            value = values[identifier]
            assert specification.minimum - TOLERANCE <= value <= specification.maximum + TOLERANCE, (
                identifier, index, value,
            )
        vibration = values["S03"]
        assert len(vibration) == 3
        for axis in vibration:
            assert -TOLERANCE <= axis <= 1.0 + TOLERANCE, ("S03", index, vibration)
        assert isinstance(values["S05"], int) and not isinstance(values["S05"], bool)
        assert values["S05"] >= 0, ("S05", index, values["S05"])

        if index == 0:
            continue
        previous = history[index - 1]
        for identifier in WALKING:
            step_size = getattr(parameters.sensors, identifier).step
            change = abs(values[identifier] - previous[identifier])
            stops = identifier == "S09" and values["S04"] in (
                Status.FAILURE.value,
                Status.MAINTENANCE.value,
            )
            if stops:
                assert values[identifier] == 0, (identifier, index, values[identifier])
            else:
                assert change <= step_size + TOLERANCE, (
                    identifier, index, previous[identifier], values[identifier],
                )
        step_size = parameters.sensors.S03.step
        for axis, (new, old) in enumerate(zip(values["S03"], previous["S03"])):
            assert abs(new - old) <= step_size + TOLERANCE, ("S03", axis, index, old, new)


@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_repository_table_walk_is_bounded(seed):
    """With the repository table, values stay in range and move at most one step."""
    _check_walk(REPOSITORY, _run(REPOSITORY, seed))


@settings(max_examples=100, deadline=None)
@given(parameter_sets(), st.integers(min_value=0, max_value=2**32 - 1))
def test_generated_table_walk_is_bounded(parameters, seed):
    """With any valid table, values stay in range and move at most one step."""
    _check_walk(parameters, _run(parameters, seed))
