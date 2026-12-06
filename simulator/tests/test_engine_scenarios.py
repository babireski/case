"""Example-based tests for the alert scenarios of simulator.engine."""

from __future__ import annotations

import copy
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared.alerts import Level
from shared.parameters import load
from shared.sensors import SENSORS, Status
from simulator.engine import Reading, Scenario, State, step

LIMIT = 40
TOLERANCE = 1e-6
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
CYCLE = timedelta(seconds=1.5)
PARAMETERS = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
# Sensor -> multiplier of its step under the scenario that affects it.
MULTIPLIER = {
    "S01": PARAMETERS.scenarios.overheat.multiplier,
    "S02": PARAMETERS.scenarios.overpressure.multiplier,
    "S09": PARAMETERS.scenarios.overspeed.multiplier,
    "S10": PARAMETERS.scenarios.drain.multiplier,
}
SEEDS = list(range(1, 11))

# Scenario -> (sensor, level) of the alert it must raise.
ALERTS: dict[Scenario, tuple[str, Level]] = {
    Scenario.OVERHEAT: ("S01", Level.WARNING),
    Scenario.OVERPRESSURE: ("S02", Level.CRITICAL),
    Scenario.OVERSPEED: ("S09", Level.WARNING),
    Scenario.DRAIN: ("S10", Level.WARNING),
    Scenario.UNSAFE: ("S06", Level.CRITICAL),
}


def run(seed: int, count: int, scenarios=frozenset()) -> list[list[Reading]]:
    """Run count cycles from the initial state and return the readings of each cycle."""
    state = State.initial(PARAMETERS)
    generator = random.Random(seed)
    return [
        step(state, generator, PARAMETERS, START + CYCLE * index, scenarios)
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
    initial = State.initial(PARAMETERS)
    start = {
        "S01": initial.temperature,
        "S02": initial.pressure,
        "S09": initial.rotation,
        "S10": initial.reservoir,
    }[identifier]
    values = [start, *series(cycles, identifier)]
    statuses = series(cycles, "S04")
    bound = MULTIPLIER[identifier] * getattr(PARAMETERS.sensors, identifier).step
    for index in range(1, len(values)):
        if identifier == "S09" and statuses[index - 1] in (Status.FAILURE, Status.MAINTENANCE):
            assert values[index] == 0  # Documented drop to zero.
            continue
        assert abs(values[index] - values[index - 1]) <= bound + TOLERANCE
    assert_in_range(cycles)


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
    state = State.initial(PARAMETERS)
    generator = random.Random(1)
    for index in range(5):
        step(state, generator, PARAMETERS, START + CYCLE * index, ["unsafe"])
    readings = step(state, generator, PARAMETERS, START + CYCLE * 5)
    barrier = next(reading for reading in readings if reading.identifier == "S06")
    assert barrier.value is True
    assert barrier.level == Level.NORMAL


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_drain_never_raises_the_reservoir(seed):
    """While drain is active the reservoir level never goes up."""
    levels = [State.initial(PARAMETERS).reservoir, *series(run(seed, 80, [Scenario.DRAIN]), "S10")]
    assert all(after <= before for before, after in zip(levels, levels[1:]))


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_pump_resumes_after_drain_is_switched_off(seed):
    """Without drain the normal pump logic refills the reservoir again."""
    state = State.initial(PARAMETERS)
    generator = random.Random(seed)
    for index in range(40):
        step(state, generator, PARAMETERS, START + CYCLE * index, [Scenario.DRAIN])
    low = state.reservoir
    assert low < 15.0
    levels = []
    for index in range(40, 400):
        readings = step(state, generator, PARAMETERS, START + CYCLE * index)
        levels.append(next(r.value for r in readings if r.identifier == "S10"))
    assert max(levels) > low + 10.0


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
@pytest.mark.parametrize(
    "scenarios",
    [
        [Scenario.OVERHEAT, Scenario.UNSAFE, Scenario.DRAIN],
        list(Scenario),
    ],
    ids=["overheat-unsafe-drain", "all-five"],
)
def test_several_scenarios_together_raise_all_their_alerts(scenarios, seed):
    """Combined scenarios raise every alert within 40 readings and stay in range."""
    cycles = run(seed, LIMIT, scenarios)
    for scenario in scenarios:
        identifier, level = ALERTS[scenario]
        assert alert_seen(cycles, identifier, level), scenario.value
    assert_in_range(cycles)


@pytest.mark.parametrize("seed", [1, 2, 3], ids=lambda seed: f"seed{seed}")
def test_strings_and_members_give_the_same_readings(seed):
    """Scenario names and Enum members are interchangeable."""
    names = ["overheat", "unsafe", "drain", "overpressure"]
    members = [Scenario(name) for name in names]
    assert run(seed, 30, names) == run(seed, 30, members)
    assert run(seed, 30, "overspeed") == run(seed, 30, Scenario.OVERSPEED)


def test_unknown_scenario_raises_and_leaves_the_state_unchanged():
    """An unknown scenario name raises ValueError before any change."""
    state = State.initial(PARAMETERS)
    generator = random.Random(1)
    state_before = copy.deepcopy(state)
    generator_before = generator.getstate()
    with pytest.raises(ValueError):
        step(state, generator, PARAMETERS, START, ["overheat", "meltdown"])
    assert state == state_before
    assert generator.getstate() == generator_before


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed{seed}")
def test_empty_scenarios_match_the_normal_mode(seed):
    """An empty set of scenarios gives exactly the readings of the default call."""
    state = State.initial(PARAMETERS)
    generator = random.Random(seed)
    other_state = State.initial(PARAMETERS)
    other_generator = random.Random(seed)
    for index in range(100):
        now = START + CYCLE * index
        assert step(state, generator, PARAMETERS, now) == step(
            other_state, other_generator, PARAMETERS, now, frozenset()
        )
