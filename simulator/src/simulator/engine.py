"""Telemetry engine of the simulator.

Each call to step advances the machine by one cycle and returns one reading per
sensor. Values follow a bounded random walk: every cycle a value moves by at
most the step of its sensor in the parameters (shared.parameters) and stays
inside the sensor range in shared.sensors.SENSORS. Temperature (S01) and
vibration (S03) follow the rotation (S09).

All tuning values (steps, smoothing, correlations, rotation, reservoir and
scenarios) come from a shared.parameters.Parameters object. Only rules stay
here: the number of vibration axes and the rounding of the values.

In normal mode the only documented exception to the step bound is that S09 drops
to exactly 0 when the machine enters FAILURE or MAINTENANCE. The reservoir (S10)
drains and refills gradually, always within its step.

Scenarios make alerts appear on purpose. Under a scenario the sensors it affects
(S01, S02, S09 and S10) move at most the multiplier of the scenario times their
step per cycle (and S09 still drops to 0 in FAILURE and MAINTENANCE). The
scenario "unsafe" sets S06 to false. The status always follows the transition
table. Without scenarios the engine behaves exactly as in normal
mode and draws the same random numbers.

Values are rounded to DECIMALS places. A step finer than the rounding grid
could be exceeded by rounding; all configured steps are multiples of 0.001, so
they are never exceeded.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from collections.abc import Iterable
from datetime import datetime
from enum import Enum

from shared.alerts import Level, Value, classify
from shared.parameters import Line, Parameters
from shared.sensors import SENSORS, Specification, Status
from simulator.transitions import INITIAL, transition

# Number of axes of the vibration sensor.
AXES = 3

# Decimals kept in every float reading (presentation, not tuning).
DECIMALS = 3


class Scenario(str, Enum):
    """Alert scenario that can be switched on in step."""

    OVERHEAT = "overheat"
    UNSAFE = "unsafe"
    OVERPRESSURE = "overpressure"
    OVERSPEED = "overspeed"
    DRAIN = "drain"


def parse_scenarios(scenarios: Iterable[Scenario | str] | Scenario | str) -> frozenset[Scenario]:
    """Return the scenarios as a set. Raises ValueError for an unknown name."""
    if isinstance(scenarios, str):
        scenarios = [scenarios]
    return frozenset(Scenario(scenario) for scenario in scenarios)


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
    """Current value of every sensor plus what the walk needs between cycles.

    Use State.initial to build one from the parameters.
    """

    temperature: float
    pressure: float
    vibration: list[float]
    power: float
    humidity: float
    rotation: int
    reservoir: float
    # Level at which the pump turns on in the current draining cycle.
    refill_below: float
    # Rotation the machine aims for while RUNNING.
    rotation_target: float
    status: Status = INITIAL
    counter: int = 0
    barrier: bool = True
    # True while the pump refills the reservoir.
    refilling: bool = False
    # Cycles left in a rotation spike.
    spike_remaining: int = 0

    @classmethod
    def initial(cls, parameters: Parameters) -> State:
        """Return the starting state defined by the parameters.

        A starting value of None for S01, S03 or S07 means the correlation
        target at the starting rotation. Float values are rounded to DECIMALS,
        like the readings.
        """
        sensors = parameters.sensors
        rotation = sensors.S09.initial
        temperature = sensors.S01.initial
        vibration = sensors.S03.initial
        power = sensors.S07.initial
        if temperature is None:
            temperature = target_temperature(parameters, rotation)
        if vibration is None:
            vibration = target_vibration(parameters, rotation)
        if power is None:
            power = target_power(parameters, rotation)
        return cls(
            temperature=round(temperature, DECIMALS),
            pressure=round(sensors.S02.initial, DECIMALS),
            vibration=[round(vibration, DECIMALS)] * AXES,
            power=round(power, DECIMALS),
            humidity=round(sensors.S08.initial, DECIMALS),
            rotation=rotation,
            reservoir=round(sensors.S10.initial, DECIMALS),
            refill_below=parameters.reservoir.initial_refill_below,
            rotation_target=float(rotation),
        )


def _target(line: Line, rotation: float) -> float:
    return line.base + line.slope * rotation


def target_temperature(parameters: Parameters, rotation: float) -> float:
    """Return the temperature (°C) the machine settles at for a rotation (RPM)."""
    return _target(parameters.correlation.temperature, rotation)


def target_vibration(parameters: Parameters, rotation: float) -> float:
    """Return the vibration (RMS) the machine settles at for a rotation (RPM)."""
    return _target(parameters.correlation.vibration, rotation)


def target_power(parameters: Parameters, rotation: float) -> float:
    """Return the power (kW) the machine settles at for a rotation (RPM)."""
    return _target(parameters.correlation.power, rotation)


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
    noise_fraction: float,
    step: float,
    generator: random.Random,
    specification: Specification,
    speed: int = 1,
) -> float:
    """Move old toward target with noise, by at most speed times the step, inside its range."""
    noise = generator.uniform(-step, step) * noise_fraction
    delta = _clamp(fraction * (target - old) + noise, -step * speed, step * speed)
    new = _clamp(old + delta, specification.minimum, specification.maximum)
    return round(new, DECIMALS)


def _update_rotation(
    state: State, generator: random.Random, parameters: Parameters, overspeed: bool
) -> None:
    """Move the rotation according to the machine status."""
    specification = SENSORS["S09"]
    settings = parameters.rotation
    if state.status in (Status.FAILURE, Status.MAINTENANCE):
        state.rotation = 0  # Documented jump: the machine stops at once.
        state.rotation_target = 0.0
        state.spike_remaining = 0
        return
    if state.status == Status.IDLE:
        state.rotation_target = 0.0
        state.spike_remaining = 0
    elif overspeed:
        state.rotation_target = parameters.scenarios.overspeed.target
        state.spike_remaining = 0
    else:
        if state.spike_remaining > 0:
            state.spike_remaining -= 1
            state.rotation_target = settings.spike.target
        elif generator.random() < settings.spike.chance:
            state.spike_remaining = settings.spike.cycles
            state.rotation_target = settings.spike.target
        else:
            wander = generator.uniform(-settings.wander, settings.wander)
            state.rotation_target = _clamp(
                state.rotation_target + wander, settings.band[0], settings.band[1]
            )
    step = parameters.sensors.S09.step
    bound = step * (parameters.scenarios.overspeed.multiplier if overspeed else 1)
    delta = _clamp(state.rotation_target - state.rotation, -bound, bound)
    state.rotation = int(_clamp(state.rotation + delta, specification.minimum, specification.maximum))


def _update_reservoir(
    state: State, generator: random.Random, parameters: Parameters, drain: bool
) -> None:
    """Drain the reservoir until the low mark, then refill it until the high mark.

    With drain the pump stays off and the level falls by the scenario step.
    """
    specification = SENSORS["S10"]
    step = parameters.sensors.S10.step
    if drain:
        state.refilling = False
        new = state.reservoir - step * parameters.scenarios.drain.multiplier
        state.reservoir = round(_clamp(new, specification.minimum, specification.maximum), DECIMALS)
        return
    if state.refilling:
        new = state.reservoir + generator.uniform(step / 2, step)
        state.reservoir = round(_clamp(new, specification.minimum, specification.maximum), DECIMALS)
        if state.reservoir >= parameters.reservoir.refill_above:
            state.refilling = False
            state.refill_below = generator.uniform(*parameters.reservoir.refill_below)
    else:
        new = state.reservoir - generator.uniform(0.0, step)
        state.reservoir = round(_clamp(new, specification.minimum, specification.maximum), DECIMALS)
        if state.reservoir <= state.refill_below:
            state.refilling = True


def step(
    state: State,
    generator: random.Random,
    parameters: Parameters,
    now: datetime,
    scenarios: Iterable[Scenario | str] = frozenset(),
) -> list[Reading]:
    """Advance the state by one cycle and return the readings of the 10 sensors.

    The state is changed in place. generator supplies all randomness, parameters
    is a validated shared.parameters.Parameters and now must be a timezone-aware
    UTC datetime, used as the timestamp of every reading. scenarios may hold any
    of the Scenario values or their names; unknown names raise ValueError.
    Without scenarios the behaviour is the normal mode.
    """
    active = parse_scenarios(scenarios)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    sensors = parameters.sensors
    smoothing = parameters.smoothing
    follow = smoothing.follow
    noise = smoothing.noise
    overheat = parameters.scenarios.overheat
    overpressure = parameters.scenarios.overpressure

    state.status = transition(state.status, generator, parameters.transitions)
    _update_rotation(state, generator, parameters, Scenario.OVERSPEED in active)

    if Scenario.OVERHEAT in active:
        state.temperature = _drift(
            state.temperature, overheat.target, follow, noise, sensors.S01.step,
            generator, SENSORS["S01"], speed=overheat.multiplier,
        )
    else:
        state.temperature = _drift(
            state.temperature, target_temperature(parameters, state.rotation), follow, noise,
            sensors.S01.step, generator, SENSORS["S01"],
        )
    if Scenario.OVERPRESSURE in active:
        state.pressure = _drift(
            state.pressure, overpressure.target, follow, noise, sensors.S02.step,
            generator, SENSORS["S02"], speed=overpressure.multiplier,
        )
    else:
        state.pressure = _drift(
            state.pressure, parameters.rest.pressure, smoothing.rest, noise, sensors.S02.step,
            generator, SENSORS["S02"],
        )
    state.barrier = Scenario.UNSAFE not in active
    vibration_target = target_vibration(parameters, state.rotation)
    state.vibration = [
        _drift(
            axis, vibration_target, follow, noise, sensors.S03.step,
            generator, SENSORS["S03"],
        )
        for axis in state.vibration
    ]
    if state.status == Status.RUNNING:
        state.counter += generator.randint(0, 1)
    state.power = _drift(
        state.power, target_power(parameters, state.rotation), follow, noise, sensors.S07.step,
        generator, SENSORS["S07"],
    )
    state.humidity = _drift(
        state.humidity, parameters.rest.humidity, smoothing.rest, noise, sensors.S08.step,
        generator, SENSORS["S08"],
    )
    _update_reservoir(state, generator, parameters, Scenario.DRAIN in active)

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
