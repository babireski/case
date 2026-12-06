"""Sensor catalog shared by the simulator and the API."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Status(str, Enum):
    """Machine status reported by sensor S04."""

    RUNNING = "RUNNING"
    IDLE = "IDLE"
    MAINTENANCE = "MAINTENANCE"
    FAILURE = "FAILURE"


@dataclass(frozen=True)
class Specification:
    """Static description of a sensor: type, unit, range and random-walk step."""

    identifier: str
    name: str
    datatype: str  # "float", "int", "float_list", "str" or "bool"
    unit: str | None
    minimum: float | None
    maximum: float | None
    step: float | None
    numeric: bool  # True when the value is a scalar that can be averaged


SENSORS: dict[str, Specification] = {
    specification.identifier: specification
    for specification in (
        Specification("S01", "Temperature", "float", "°C", 20.0, 1000.0, 5.0, True),
        Specification("S02", "Pressure", "float", "bar", 0.0, 250.0, 2.0, True),
        Specification("S03", "Vibration", "float_list", "RMS", 0.0, 1.0, 0.05, False),
        Specification("S04", "Machine status", "str", None, None, None, None, False),
        Specification("S05", "Part counter", "int", "units", 0, None, None, True),
        Specification("S06", "Safety barrier", "bool", None, None, None, None, False),
        Specification("S07", "Power consumption", "float", "kW", 10.0, 150.0, 2.0, True),
        Specification("S08", "Humidity", "float", "%", 30.0, 90.0, 0.5, True),
        Specification("S09", "Rotation", "int", "RPM", 0, 3600, 80, True),
        Specification("S10", "Reservoir level", "float", "%", 0.0, 100.0, 0.3, True),
    )
}

# Identifiers of sensors whose values can be averaged.
NUMERIC: tuple[str, ...] = tuple(
    specification.identifier for specification in SENSORS.values() if specification.numeric
)
