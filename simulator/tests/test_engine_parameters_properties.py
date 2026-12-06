"""Property-based tests of simulator.engine with generated parameters."""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shared.parameters import SCHEMA, Parameters, load, serialize, validate
from shared.sensors import SENSORS, Status
from shared.transitions import ALLOWED
from simulator.engine import Scenario, State, step

READINGS = 200
ROTATION_MAXIMUM = SENSORS["S09"].maximum
TOLERANCE = 1e-9
START = datetime(2025, 1, 1, tzinfo=timezone.utc)
CYCLE = timedelta(seconds=1.5)
REPOSITORY = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
STOPPED = (Status.FAILURE.value, Status.MAINTENANCE.value)

# Scalar sensors and the S03 axes, all checked against range and step.
SCALARS = ("S01", "S02", "S07", "S08", "S09", "S10")

# Scenario -> (affected sensor, parameters section name).
AFFECTED = {
    Scenario.OVERHEAT: ("S01", "overheat"),
    Scenario.OVERPRESSURE: ("S02", "overpressure"),
    Scenario.OVERSPEED: ("S09", "overspeed"),
    Scenario.DRAIN: ("S10", "drain"),
}


def _real(leaf: dict[str, Any], grid: bool) -> st.SearchStrategy[float]:
    """Draw a real inside the bounds of a schema leaf; grid keeps multiples of 0.001."""
    minimum, maximum = leaf["minimum"], leaf["maximum"]
    if grid:
        low = 1 if leaf["exclusive_minimum"] else math.ceil(minimum * 1000)
        return st.integers(low, math.floor(maximum * 1000)).map(lambda number: number / 1000)
    return st.floats(minimum, maximum, allow_nan=False, allow_infinity=False)


def _leaf(leaf: dict[str, Any], name: str) -> st.SearchStrategy[Any]:
    kind = leaf["type"]
    grid = name in ("step", "initial")
    if kind == "integer":
        low = int(leaf["minimum"]) + (1 if leaf["exclusive_minimum"] else 0)
        strategy = st.integers(low, int(leaf["maximum"]))
    elif kind == "real":
        strategy = _real(leaf, grid)
    else:
        element = (
            st.integers(int(leaf["minimum"]), int(leaf["maximum"]))
            if kind == "integer_range"
            else _real(leaf, True)
        )
        strategy = st.tuples(element, element).map(lambda pair: sorted(pair))
    if leaf["nullable"]:
        strategy = st.one_of(st.none(), strategy)
    return strategy


def _node(node: dict[str, Any], name: str = "") -> st.SearchStrategy[Any]:
    if "fields" in node:
        return st.fixed_dictionaries({key: _node(child, key) for key, child in node["fields"].items()})
    return _leaf(node, name)


@st.composite
def transitions(draw) -> dict[str, dict[str, float]]:
    """Build valid transition rows with random weights, so every status is reached."""
    data: dict[str, dict[str, float]] = {}
    for status in Status:
        targets = (status, *ALLOWED[status])
        weights = [draw(st.integers(0, 10)) for _ in targets]
        if sum(weights) == 0:
            weights[0] = 1
        total = sum(weights)
        data[status.value] = {t.value: w / total for t, w in zip(targets, weights)}
    return data


@st.composite
def correlation(draw) -> dict[str, dict[str, float]]:
    """Build lines whose target stays inside the sensor range for every rotation."""
    result = {}
    for key, line in SCHEMA["correlation"]["fields"].items():
        base_leaf, slope_leaf = line["fields"]["base"], line["fields"]["slope"]
        maximum = float(base_leaf["maximum"])
        base = draw(_real(base_leaf, False))
        limit = (maximum - base) / ROTATION_MAXIMUM
        while base + limit * ROTATION_MAXIMUM > maximum:
            limit = math.nextafter(limit, 0.0)
        slope = draw(st.floats(0.0, min(float(slope_leaf["maximum"]), max(limit, 0.0)), allow_nan=False))
        result[key] = {"base": base, "slope": slope}
    return result


@st.composite
def parameter_sets(draw) -> Parameters:
    """Build a valid parameter set with every section generated from the schema."""
    data = serialize(REPOSITORY)
    data["transitions"] = draw(transitions())
    for section in data:
        if section == "correlation":
            data[section] = draw(correlation())
        elif section != "transitions":
            data[section] = draw(_node({"fields": SCHEMA[section]["fields"]}))
    return validate(data)


def _values(state: State) -> dict[str, Any]:
    return {
        "S01": state.temperature,
        "S02": state.pressure,
        "S03": list(state.vibration),
        "S07": state.power,
        "S08": state.humidity,
        "S09": state.rotation,
        "S10": state.reservoir,
    }


def _run(parameters: Parameters, seed: int, scenarios: tuple[Scenario, ...]):
    """Return the initial values and the readings (as value dicts) of READINGS cycles."""
    generator = random.Random(seed)
    state = State.initial(parameters)
    initial = _values(state)
    history = []
    for index in range(READINGS):
        readings = step(state, generator, parameters, START + CYCLE * index, scenarios)
        history.append({reading.identifier: reading.value for reading in readings})
    return initial, history


def _check(parameters: Parameters, seed: int, scenario: Scenario | None) -> None:
    """Check range and step bounds of every cycle, with the scenario widening one sensor."""
    scenarios = (scenario,) if scenario else ()
    widened, multiplier = None, 1
    if scenario in AFFECTED:
        widened, section = AFFECTED[scenario]
        multiplier = getattr(parameters.scenarios, section).multiplier
    initial, history = _run(parameters, seed, scenarios)
    previous = initial
    for index, values in enumerate(history):
        for identifier in SCALARS:
            specification = SENSORS[identifier]
            value = values[identifier]
            assert specification.minimum - TOLERANCE <= value <= specification.maximum + TOLERANCE, (
                identifier, index, value,
            )
            if identifier == "S09" and values["S04"] in STOPPED:
                assert value == 0, (identifier, index, value)
                continue
            bound = getattr(parameters.sensors, identifier).step
            if identifier == widened:
                bound *= multiplier
            assert abs(value - previous[identifier]) <= bound + TOLERANCE, (
                identifier, index, previous[identifier], value,
            )
        specification = SENSORS["S03"]
        assert len(values["S03"]) == 3
        for axis, (new, old) in enumerate(zip(values["S03"], previous["S03"])):
            assert specification.minimum - TOLERANCE <= new <= specification.maximum + TOLERANCE
            assert abs(new - old) <= parameters.sensors.S03.step + TOLERANCE, (
                "S03", axis, index, old, new,
            )
        previous = values


seeds = st.integers(min_value=0, max_value=2**32 - 1)


@settings(max_examples=100, deadline=None)
@given(parameter_sets(), seeds)
def test_normal_mode_stays_in_range_and_within_step(parameters, seed):
    """Without a scenario every numeric sensor stays in range and moves at most its step."""
    _check(parameters, seed, None)


@pytest.mark.parametrize("scenario", list(AFFECTED), ids=lambda scenario: scenario.value)
@settings(max_examples=100, deadline=None)
@given(parameter_sets(), seeds)
def test_scenario_widens_only_the_affected_sensor(scenario, parameters, seed):
    """A scenario allows the multiplier times the step on its sensor only."""
    _check(parameters, seed, scenario)


@settings(max_examples=100, deadline=None)
@given(parameter_sets(), seeds)
def test_unsafe_scenario_opens_the_barrier(parameters, seed):
    """The unsafe scenario reports S06 as false in every reading and keeps normal bounds."""
    _, history = _run(parameters, seed, (Scenario.UNSAFE,))
    assert all(values["S06"] is False for values in history)
    _check(parameters, seed, Scenario.UNSAFE)
