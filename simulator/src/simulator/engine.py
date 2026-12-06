"""Telemetry engine of the simulator.

Each call to step advances the machine by one cycle and returns one reading per
sensor. Values follow a bounded random walk: every cycle a value moves by at
most the step of its sensor in shared.sensors.SENSORS and stays inside the
sensor range. Temperature (S01) and vibration (S03) follow the rotation (S09).

The only documented exception to the step bound is that S09 drops to exactly 0
when the machine enters FAILURE or MAINTENANCE. The reservoir (S10) drains and
refills gradually, always within its step.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime

from shared.alerts import Level, Value, classify
from shared.sensors import SENSORS, Specification, Status
from shared.transitions import Table
from simulator.transitions import INITIAL, transition

# Rotation (RPM) the machine aims for while RUNNING. The target wanders inside
# this band, so the rotation alert (above 3200 RPM) needs a spike.
ROTATION_NORMAL_MINIMUM = 1500
ROTATION_NORMAL_MAXIMUM = 3000
# Largest change of the rotation target per cycle.
ROTATION_TARGET_WANDER = 150
# Chance per cycle of a rotation spike, its target and its length in cycles.
SPIKE_PROBABILITY = 0.005
SPIKE_TARGET = 3400
SPIKE_LENGTH = 10

# Temperature (°C) = base + factor * rotation. At 3600 RPM this is about 724 °C,
# below the alert threshold of 850 °C.
TEMPERATURE_BASE = 40.0
TEMPERATURE_FACTOR = 0.19
# Vibration (RMS) = base + factor * rotation.
VIBRATION_BASE = 0.02
VIBRATION_FACTOR = 0.00016
# Power (kW) = base + factor * rotation. At 3600 RPM this is 138 kW.
POWER_BASE = 30.0
POWER_FACTOR = 0.03

# Resting values that the uncorrelated sensors drift toward.
PRESSURE_CENTER = 100.0
HUMIDITY_CENTER = 60.0

# Fraction of the distance to the target covered per cycle.
FOLLOW_FRACTION = 0.1
# Fraction used for the slow pull toward the resting values.
REST_FRACTION = 0.02
# Noise per cycle as a fraction of the sensor step.
NOISE_FRACTION = 0.3

# Reservoir level (%) at which the pump turns off.
REFILL_ABOVE = 90.0
# Range (%) of the level at which the pump turns on. A new low mark is drawn
# uniformly from this range at the start of each draining cycle.
REFILL_BELOW_RANGE = (10.0, 25.0)
# Low mark (%) of the first draining cycle.
INITIAL_REFILL_BELOW = 20.0

# Number of axes of the vibration sensor.
VIBRATION_AXES = 3

# Decimals kept per sensor. All steps are multiples of the rounding grid, so
# rounding never pushes a change beyond its step.
DECIMALS = 2
VIBRATION_DECIMALS = 3


@dataclass(frozen=True)
class Reading:
    """One sensor value at one moment."""

    identifier: str
    value: Value
    timestamp: datetime
    level: Level

    def to_document(self) -> dict:
        """Return the MongoDB document of the reading."""
        value = list(self.value) if isinstance(self.value, list) else self.value
        return {
            "identifier": self.identifier,
            "value": value,
            "timestamp": self.timestamp,
            "level": self.level.value,
        }


@dataclass
class State:
    """Current value of every sensor plus what the walk needs between cycles."""

    status: Status = INITIAL
    temperature: float = 400.0
    pressure: float = 100.0
    vibration: list[float] = field(default_factory=lambda: [0.3, 0.3, 0.3])
    counter: int = 0
    barrier: bool = True
    power: float = 90.0
    humidity: float = 60.0
    rotation: int = 2000
    reservoir: float = 100.0
    # True while the pump refills the reservoir.
    refilling: bool = False
    # Level at which the pump turns on in the current draining cycle.
    refill_below: float = INITIAL_REFILL_BELOW
    # Rotation the machine aims for while RUNNING.
    rotation_target: float = 2000.0
    # Cycles left in a rotation spike.
    spike_remaining: int = 0

    @classmethod
    def initial(cls) -> State:
        """Return a state with plausible values inside the normal ranges."""
        return cls(
            temperature=target_temperature(2000),
            vibration=[round(target_vibration(2000), VIBRATION_DECIMALS)] * VIBRATION_AXES,
            power=target_power(2000),
        )


def target_temperature(rotation: float) -> float:
    """Return the temperature (°C) the machine settles at for a rotation (RPM)."""
    return TEMPERATURE_BASE + TEMPERATURE_FACTOR * rotation


def target_vibration(rotation: float) -> float:
    """Return the vibration (RMS) the machine settles at for a rotation (RPM)."""
    return VIBRATION_BASE + VIBRATION_FACTOR * rotation


def target_power(rotation: float) -> float:
    """Return the power (kW) the machine settles at for a rotation (RPM)."""
    return POWER_BASE + POWER_FACTOR * rotation


def _clamp(value: float, minimum: float | None, maximum: float | None) -> float:
    if minimum is not None:
        value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value


def _drift(
    old: float,
    target: float,
    fraction: float,
    generator: random.Random,
    specification: Specification,
    decimals: int = DECIMALS,
) -> float:
    """Move old toward target with noise, by at most the sensor step, inside its range."""
    step = specification.step
    noise = generator.uniform(-step, step) * NOISE_FRACTION
    delta = _clamp(fraction * (target - old) + noise, -step, step)
    new = _clamp(old + delta, specification.minimum, specification.maximum)
    return round(new, decimals)


def _update_rotation(state: State, generator: random.Random) -> None:
    """Move the rotation according to the machine status."""
    specification = SENSORS["S09"]
    if state.status in (Status.FAILURE, Status.MAINTENANCE):
        state.rotation = 0  # Documented jump: the machine stops at once.
        state.rotation_target = 0.0
        state.spike_remaining = 0
        return
    if state.status == Status.IDLE:
        state.rotation_target = 0.0
        state.spike_remaining = 0
    else:
        if state.spike_remaining > 0:
            state.spike_remaining -= 1
            state.rotation_target = SPIKE_TARGET
        elif generator.random() < SPIKE_PROBABILITY:
            state.spike_remaining = SPIKE_LENGTH
            state.rotation_target = SPIKE_TARGET
        else:
            wander = generator.uniform(-ROTATION_TARGET_WANDER, ROTATION_TARGET_WANDER)
            state.rotation_target = _clamp(
                state.rotation_target + wander,
                ROTATION_NORMAL_MINIMUM,
                ROTATION_NORMAL_MAXIMUM,
            )
    delta = _clamp(state.rotation_target - state.rotation, -specification.step, specification.step)
    state.rotation = int(_clamp(state.rotation + delta, specification.minimum, specification.maximum))


def _update_reservoir(state: State, generator: random.Random) -> None:
    """Drain the reservoir until the low mark, then refill it until the high mark."""
    specification = SENSORS["S10"]
    step = specification.step
    if state.refilling:
        new = state.reservoir + generator.uniform(step / 2, step)
        state.reservoir = round(_clamp(new, specification.minimum, specification.maximum), DECIMALS)
        if state.reservoir >= REFILL_ABOVE:
            state.refilling = False
            state.refill_below = generator.uniform(*REFILL_BELOW_RANGE)
    else:
        new = state.reservoir - generator.uniform(0.0, step)
        state.reservoir = round(_clamp(new, specification.minimum, specification.maximum), DECIMALS)
        if state.reservoir <= state.refill_below:
            state.refilling = True

def step(
    state: State,
    generator: random.Random,
    table: Table,
    now: datetime,
) -> list[Reading]:
    """Advance the state by one cycle and return the readings of the 10 sensors.

    The state is changed in place. generator supplies all randomness, table is a
    validated transition table and now must be a timezone-aware UTC datetime, used
    as the timestamp of every reading.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    state.status = transition(state.status, generator, table)
    _update_rotation(state, generator)

    state.temperature = _drift(
        state.temperature, target_temperature(state.rotation), FOLLOW_FRACTION,
        generator, SENSORS["S01"],
    )
    state.pressure = _drift(
        state.pressure, PRESSURE_CENTER, REST_FRACTION, generator, SENSORS["S02"]
    )
    vibration_target = target_vibration(state.rotation)
    state.vibration = [
        _drift(axis, vibration_target, FOLLOW_FRACTION, generator, SENSORS["S03"], VIBRATION_DECIMALS)
        for axis in state.vibration
    ]
    if state.status == Status.RUNNING:
        state.counter += generator.randint(0, 1)
    state.power = _drift(
        state.power, target_power(state.rotation), FOLLOW_FRACTION, generator, SENSORS["S07"]
    )
    state.humidity = _drift(
        state.humidity, HUMIDITY_CENTER, REST_FRACTION, generator, SENSORS["S08"]
    )
    _update_reservoir(state, generator)

    values: dict[str, Value] = {
        "S01": state.temperature,
        "S02": state.pressure,
        "S03": list(state.vibration),
        "S04": state.status.value,
        "S05": state.counter,
        "S06": state.barrier,
        "S07": state.power,
        "S08": state.humidity,
        "S09": state.rotation,
        "S10": state.reservoir,
    }
    return [
        Reading(identifier, value, now, classify(identifier, value))
        for identifier, value in values.items()
    ]
