"""Property-based tests for the rotation (S09) in FAILURE and MAINTENANCE."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from shared.parameters import Parameters, load, replace
from shared.sensors import Status
from simulator.engine import State, step

STEPS = 300
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
INTERVAL = timedelta(seconds=1.5)
STOPPED = (Status.FAILURE.value, Status.MAINTENANCE.value)
REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
ROTATION_STEP = REPOSITORY.sensors.S09.step

# Stay probabilities are capped so every status is left within a few steps and
# the machine reaches FAILURE and MAINTENANCE often.
_stay = st.floats(min_value=0.0, max_value=0.8, allow_nan=False, allow_infinity=False)
_failure_share = st.floats(min_value=0.2, max_value=1.0, allow_nan=False, allow_infinity=False)


@st.composite
def failing_parameters(draw) -> Parameters:
    """Build a valid table in which FAILURE and MAINTENANCE happen often."""
    running_stay = draw(_stay)
    failure_share = draw(_failure_share)
    running_failure = (1.0 - running_stay) * failure_share
    return replace(
        REPOSITORY,
        "transitions",
        {
            "RUNNING": {
                "RUNNING": running_stay,
                "FAILURE": running_failure,
                "IDLE": 1.0 - running_stay - running_failure,
            },
            "IDLE": {"IDLE": (idle_stay := draw(_stay)), "RUNNING": 1.0 - idle_stay},
            "FAILURE": {
                "FAILURE": (failure_stay := draw(_stay)),
                "MAINTENANCE": 1.0 - failure_stay,
            },
            "MAINTENANCE": {
                "MAINTENANCE": (maintenance_stay := draw(_stay)),
                "IDLE": 1.0 - maintenance_stay,
            },
        }
    )


def _run(parameters: Parameters, seed: int, steps: int) -> list[dict[str, object]]:
    """Run the engine and return the readings of each step as a dict by identifier."""
    generator = random.Random(seed)
    state = State.initial(parameters)
    history = []
    for index in range(steps):
        readings = step(state, generator, parameters, START + index * INTERVAL)
        history.append({reading.identifier: reading.value for reading in readings})
    return history


@settings(max_examples=100, deadline=None)
@given(failing_parameters(), st.integers(min_value=0, max_value=2**32 - 1))
def test_rotation_is_zero_while_failed_or_in_maintenance(parameters, seed):
    """Whenever the status is FAILURE or MAINTENANCE, the rotation is exactly 0."""
    stopped_steps = 0
    for values in _run(parameters, seed, STEPS):
        if values["S04"] in STOPPED:
            stopped_steps += 1
            assert values["S09"] == 0
            assert isinstance(values["S09"], int)
    # The generated tables must exercise the property, not skip it.
    assert stopped_steps > 0


@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_forced_cycle_stops_on_failure_and_restarts_within_step(seed):
    """In a fixed cycle the rotation is 0 when stopped and restarts within its step."""
    parameters = replace(
        REPOSITORY,
        "transitions",
        {
            "RUNNING": {"FAILURE": 1.0},
            "FAILURE": {"MAINTENANCE": 1.0},
            "MAINTENANCE": {"IDLE": 1.0},
            "IDLE": {"RUNNING": 1.0},
        }
    )
    history = _run(parameters, seed, STEPS)
    assert [values["S04"] for values in history[:4]] == [
        "FAILURE",
        "MAINTENANCE",
        "IDLE",
        "RUNNING",
    ]
    previous = State.initial(parameters).rotation
    for values in history:
        if values["S04"] in STOPPED:
            assert values["S09"] == 0
        assert values["S09"] - previous <= ROTATION_STEP
        previous = values["S09"]
