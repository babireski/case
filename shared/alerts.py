"""Alert rules shared by the simulator and the API.

To add a rule, write a function that takes a value and returns a Level, then
register it in RULES under the sensor identifier. Sensors without an entry
are always NORMAL.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum

from shared.sensors import SENSORS, Status

Value = float | int | bool | str | list[float]


class Level(str, Enum):
    """Alert level of a reading."""

    NORMAL = "NORMAL"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


def _temperature(value: Value) -> Level:
    return Level.WARNING if value > 850.0 else Level.NORMAL


def _pressure(value: Value) -> Level:
    return Level.CRITICAL if value > 200.0 else Level.NORMAL


def _status(value: Value) -> Level:
    # Values read from MongoDB are plain strings; Status is a str Enum, so both compare equal.
    return Level.WARNING if value == Status.FAILURE else Level.NORMAL


def _barrier(value: Value) -> Level:
    return Level.CRITICAL if value is False else Level.NORMAL


def _rotation(value: Value) -> Level:
    return Level.WARNING if value > 3200 else Level.NORMAL


def _reservoir(value: Value) -> Level:
    return Level.WARNING if value < 15.0 else Level.NORMAL


# Sensor identifier -> rule. S03, S05, S07 and S08 have no rule and are always NORMAL.
RULES: dict[str, Callable[[Value], Level]] = {
    "S01": _temperature,
    "S02": _pressure,
    "S04": _status,
    "S06": _barrier,
    "S09": _rotation,
    "S10": _reservoir,
}


def classify(identifier: str, value: Value) -> Level:
    """Return the alert level of a reading.

    Raises ValueError if identifier is not in the sensor catalog.
    """
    if identifier not in SENSORS:
        raise ValueError(f"Unknown sensor identifier: {identifier!r}")
    rule = RULES.get(identifier)
    return rule(value) if rule else Level.NORMAL
