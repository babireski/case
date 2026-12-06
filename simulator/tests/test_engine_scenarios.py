"""Example-based tests for the alert scenarios of simulator.engine."""

from __future__ import annotations

import copy
import random
from datetime import datetime, timedelta, timezone
from itertools import groupby
from pathlib import Path

import pytest

from shared.alerts import Level
from shared.sensors import SENSORS, Status
from shared.transitions import allowed, load
from simulator.engine import (
    FAILURE_DWELL,
    MULTIPLIER,
    Reading,
    Scenario,
    State,
    step,
)

LIMIT = 40
TOLERANCE = 1e-6
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
CYCLE = timedelta(seconds=1.5)
TABLE = load(Path(__file__).resolve().parents[2] / "config" / "transitions.json")
SEEDS = list(range(1, 11))

# Scenario -> (sensor, level) of the alert it must raise.
ALERTS: dict[Scenario, tuple[str, Level]] = {
    Scenario.OVERHEAT: ("S01", Level.WARNING),
    Scenario.OVERPRESSURE: ("S02", Level.CRITICAL),
    Scenario.OVERSPEED: ("S09", Level.WARNING),
    Scenario.DRAIN: ("S10", Level.WARNING),
    Scenario.UNSAFE: ("S06", Level.CRITICAL),
    Scenario.FAILURE: ("S04", Level.WARNING),
}


def run(seed: int, count: int, scenarios=frozenset()) -> list[list[Reading]]:
    """Run count cycles from the initial state and return the readings of each cycle."""
    state = State.initial()
    generator = random.Random(seed)
    return [
        step(state, generator, TABLE, START + CYCLE * index, scenarios)
        for index in range(count)
    ]


def series(cycles: list[list[Reading]], identifier: str) -> list:
    """Return the values of one sensor over the cycles."""
    return [
        reading.value for cycle in cycles for reading in cycle if reading.identifier == identifier
    ]


def alert_seen(cycles: list[list[Reading]], identifier: str, level: Level) -> bool:
    """Return True if the sensor reaches the level in any cycle."""
    return any(
        reading.identifier == identifier and reading.level == level
        for cycle in cycles
        for reading in cycle
    )


def assert_in_range(cycles: list[list[Reading]]) -> None:
    """Check that every numeric value lies inside its sensor range."""
    for identifier in ("S01", "S02", "S07", "S08", "S09", "S10"):
        specification = SENSORS[identifier]
        for value in series(cycles, identifier):
            assert specification.minimum <= value <= specification.maximum, identifier
    for axes in series(cycles, "S03"):
        for value in axes:
            assert SENSORS["S03"].minimum <= value <= SENSORS["S03"].maximum


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
@pytest.mark.parametrize("scenario", list(Scenario), ids=lambda scenario: scenario.value)
def test_scenario_reaches_its_alert_within_the_limit(scenario, seed):
    """Each scenario alone raises its alert within 40 readings."""
    identifier, level = ALERTS[scenario]
    cycles = run(seed, LIMIT, [scenario])
    assert alert_seen(cycles, identifier, level)


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
@pytest.mark.parametrize(
    ("scenario", "identifier"),
    [
        (Scenario.OVERHEAT, "S01"),
        (Scenario.OVERPRESSURE, "S02"),
        (Scenario.OVERSPEED, "S09"),
        (Scenario.DRAIN, "S10"),
    ],
    ids=lambda parameter: getattr(parameter, "value", parameter),
)
def test_affected_sensor_stays_within_multiplied_step(scenario, identifier, seed):
    """The affected sensor moves at most multiplier times its step and stays in range."""
    cycles = run(seed, 150, [scenario])
    initial = State.initial()
    start = {
        "S01": initial.temperature,
        "S02": initial.pressure,
        "S09": initial.rotation,
        "S10": initial.reservoir,
    }[identifier]
    values = [start, *series(cycles, identifier)]
    statuses = series(cycles, "S04")
    bound = MULTIPLIER[identifier] * SENSORS[identifier].step
    for index in range(1, len(values)):
        if identifier == "S09" and statuses[index - 1] in (Status.FAILURE, Status.MAINTENANCE):
            assert values[index] == 0  # Documented drop to zero.
            continue
        assert abs(values[index] - values[index - 1]) <= bound + TOLERANCE
    assert_in_range(cycles)


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_failure_uses_only_allowed_transitions(seed):
    """Every change of status under failure is an allowed transition."""
    statuses = series(run(seed, 100, [Scenario.FAILURE]), "S04")
    for before, after in zip(statuses, statuses[1:]):
        assert before == after or allowed(before, after)


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_failure_walks_the_cycle_holding_each_status(seed):
    """Failure visits every status in order and holds each for the dwell time."""
    cycles = run(seed, 24, [Scenario.FAILURE])
    statuses = [Status(value) for value in series(cycles, "S04")]
    runs = [(status, len(list(group))) for status, group in groupby(statuses)]
    order = [status for status, _ in runs]
    assert order[:5] == [
        Status.RUNNING,
        Status.FAILURE,
        Status.MAINTENANCE,
        Status.IDLE,
        Status.RUNNING,
    ]
    assert all(length == FAILURE_DWELL for _, length in runs[:4])


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_failure_stops_the_rotation(seed):
    """The rotation is 0 while the status is FAILURE or MAINTENANCE."""
    cycles = run(seed, 40, [Scenario.FAILURE])
    for status, rotation in zip(series(cycles, "S04"), series(cycles, "S09")):
        if status in (Status.FAILURE, Status.MAINTENANCE):
            assert rotation == 0


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_unsafe_keeps_the_barrier_open_in_every_reading(seed):
    """Under unsafe the barrier reading is false and critical in every cycle."""
    cycles = run(seed, 100, [Scenario.UNSAFE])
    assert series(cycles, "S06") == [False] * 100
    assert all(
        reading.level == Level.CRITICAL
        for cycle in cycles
        for reading in cycle
        if reading.identifier == "S06"
    )


def test_unsafe_off_restores_the_barrier_on_the_next_reading():
    """After unsafe is switched off the barrier reads true again at once."""
    state = State.initial()
    generator = random.Random(1)
    for index in range(5):
        step(state, generator, TABLE, START + CYCLE * index, ["unsafe"])
    readings = step(state, generator, TABLE, START + CYCLE * 5)
    barrier = next(reading for reading in readings if reading.identifier == "S06")
    assert barrier.value is True
    assert barrier.level == Level.NORMAL


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_drain_never_raises_the_reservoir(seed):
    """While drain is active the reservoir level never goes up."""
    levels = [State.initial().reservoir, *series(run(seed, 80, [Scenario.DRAIN]), "S10")]
    assert all(after <= before for before, after in zip(levels, levels[1:]))


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_pump_resumes_after_drain_is_switched_off(seed):
    """Without drain the normal pump logic refills the reservoir again."""
    state = State.initial()
    generator = random.Random(seed)
    for index in range(40):
        step(state, generator, TABLE, START + CYCLE * index, [Scenario.DRAIN])
    low = state.reservoir
    assert low < 15.0
    levels = []
    for index in range(40, 400):
        readings = step(state, generator, TABLE, START + CYCLE * index)
        levels.append(next(r.value for r in readings if r.identifier == "S10"))
    assert max(levels) > low + 10.0


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
@pytest.mark.parametrize(
    "scenarios",
    [
        [Scenario.OVERHEAT, Scenario.UNSAFE, Scenario.DRAIN],
        list(Scenario),
    ],
    ids=["overheat-unsafe-drain", "all-six"],
)
def test_several_scenarios_together_raise_all_their_alerts(scenarios, seed):
    """Combined scenarios raise every alert within 40 readings and stay in range.

    With failure active, the S09 alert is excluded because failure stops the machine.
    """
    cycles = run(seed, LIMIT, scenarios)
    for scenario in scenarios:
        if Scenario.FAILURE in scenarios and scenario == Scenario.OVERSPEED:
            continue  # Covered by the test below.
        identifier, level = ALERTS[scenario]
        assert alert_seen(cycles, identifier, level), scenario.value
    assert_in_range(cycles)


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_failure_prevents_overspeed_alert(seed):
    """Failure stops the machine, so overspeed cannot reach its target in the same run."""
    cycles = run(seed, LIMIT, [Scenario.OVERSPEED, Scenario.FAILURE])
    assert all(value <= 3200 for value in series(cycles, "S09"))
    assert alert_seen(cycles, "S04", Level.WARNING)


@pytest.mark.parametrize("seed", [1, 2, 3], ids=lambda seed: f"seed{seed}")
def test_strings_and_members_give_the_same_readings(seed):
    """Scenario names and Enum members are interchangeable."""
    names = ["overheat", "unsafe", "drain", "failure"]
    members = [Scenario(name) for name in names]
    assert run(seed, 30, names) == run(seed, 30, members)
    assert run(seed, 30, "overspeed") == run(seed, 30, Scenario.OVERSPEED)


def test_unknown_scenario_raises_and_leaves_the_state_unchanged():
    """An unknown scenario name raises ValueError before any change."""
    state = State.initial()
    generator = random.Random(1)
    state_before = copy.deepcopy(state)
    generator_before = generator.getstate()
    with pytest.raises(ValueError):
        step(state, generator, TABLE, START, ["overheat", "meltdown"])
    assert state == state_before
    assert generator.getstate() == generator_before


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_empty_scenarios_match_the_normal_mode(seed):
    """An empty set of scenarios gives exactly the readings of the default call."""
    state = State.initial()
    generator = random.Random(seed)
    other_state = State.initial()
    other_generator = random.Random(seed)
    for index in range(100):
        now = START + CYCLE * index
        assert step(state, generator, TABLE, now) == step(
            other_state, other_generator, TABLE, now, frozenset()
        )
