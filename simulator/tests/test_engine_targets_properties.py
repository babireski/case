"""Property-based tests for the rotation-correlated targets of the engine."""

from __future__ import annotations

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from shared.alerts import Level, classify
from shared.parameters import load
from shared.sensors import SENSORS
from simulator.engine import target_power, target_temperature, target_vibration

PARAMETERS = load(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
ROTATION = SENSORS["S09"]
rotations = st.integers(min_value=int(ROTATION.minimum), max_value=int(ROTATION.maximum))


@st.composite
def ordered_rotations(draw) -> tuple[int, int]:
    """Draw two rotations in the sensor range, the first not above the second."""
    first = draw(rotations)
    second = draw(st.integers(min_value=first, max_value=int(ROTATION.maximum)))
    return first, second


@settings(max_examples=200)
@given(ordered_rotations())
def test_temperature_and_vibration_targets_do_not_decrease(pair: tuple[int, int]) -> None:
    """A higher rotation never lowers the temperature or vibration target."""
    low, high = pair
    assert target_temperature(PARAMETERS, low) <= target_temperature(PARAMETERS, high)
    assert target_vibration(PARAMETERS, low) <= target_vibration(PARAMETERS, high)


@settings(max_examples=200)
@given(ordered_rotations())
def test_power_target_does_not_decrease(pair: tuple[int, int]) -> None:
    """A higher rotation never lowers the power target."""
    low, high = pair
    assert target_power(PARAMETERS, low) <= target_power(PARAMETERS, high)


@settings(max_examples=200)
@given(rotations)
def test_targets_stay_inside_sensor_ranges(rotation: int) -> None:
    """Every target lies inside the range of its sensor."""
    for identifier, value in (
        ("S01", target_temperature(PARAMETERS, rotation)),
        ("S03", target_vibration(PARAMETERS, rotation)),
        ("S07", target_power(PARAMETERS, rotation)),
    ):
        specification = SENSORS[identifier]
        assert specification.minimum <= value <= specification.maximum


def test_temperature_target_at_maximum_rotation_raises_no_alert() -> None:
    """The temperature target at full rotation stays below the alert threshold."""
    temperature = target_temperature(PARAMETERS, int(ROTATION.maximum))
    assert temperature < 850.0
    assert classify("S01", temperature) == Level.NORMAL
