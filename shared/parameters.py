"""Simulation parameters shared by the simulator and the API.

All tuning values of the simulation live in one JSON document (by default
config/parameters.json) with eight sections, in this order: transitions,
sensors, smoothing, correlation, rest, rotation, reservoir and scenarios.

SCHEMA describes every section and field (Portuguese label, unit, bounds and
effect) as plain data, and validate takes its bounds from SCHEMA, so the two
cannot disagree. Rules that are not tuning stay in code: which status moves
are allowed (shared.transitions.ALLOWED), the sensor catalog (shared.sensors)
and the structure of the engine.

Every error message starts with the dotted path of the offending field, for
example "scenarios.overheat.target: must be between 20.0 and 1000.0, got 1200".
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from typing import Any

from shared.sensors import SENSORS, Status
from shared.transitions import ALLOWED, Table

# Sections in the order of the document and of the screen.
SECTIONS: tuple[str, ...] = (
    "transitions",
    "sensors",
    "smoothing",
    "correlation",
    "rest",
    "rotation",
    "reservoir",
    "scenarios",
)

# Tolerance for the sum of a transition row.
_TOLERANCE = 1e-6


@dataclass(frozen=True)
class SensorTuning:
    """Step and starting value of one sensor. initial None means the correlation target."""

    step: float
    initial: float | None


@dataclass(frozen=True)
class Sensors:
    """Tuning of the sensors that follow a random walk, one entry per identifier."""

    S01: SensorTuning
    S02: SensorTuning
    S03: SensorTuning
    S07: SensorTuning
    S08: SensorTuning
    S09: SensorTuning
    S10: SensorTuning


@dataclass(frozen=True)
class Smoothing:
    """How values follow their targets and how much noise they carry."""

    follow: float
    rest: float
    noise: float


@dataclass(frozen=True)
class Line:
    """Target of a sensor as a straight line of the rotation: base + slope * rotation."""

    base: float
    slope: float


@dataclass(frozen=True)
class Correlation:
    """Sensors whose target follows the rotation."""

    temperature: Line
    vibration: Line
    power: Line


@dataclass(frozen=True)
class Rest:
    """Values that pressure and humidity move toward when no scenario is active."""

    pressure: float
    humidity: float


@dataclass(frozen=True)
class Spike:
    """Occasional rotation spike."""

    chance: float
    cycles: int
    target: int


@dataclass(frozen=True)
class Rotation:
    """Rotation the machine aims for while RUNNING."""

    band: tuple[int, int]
    wander: float
    spike: Spike


@dataclass(frozen=True)
class Reservoir:
    """Pump behaviour of the reservoir."""

    refill_above: float
    refill_below: tuple[float, float]
    initial_refill_below: float


@dataclass(frozen=True)
class Excursion:
    """Scenario that pushes a sensor toward a target at a multiple of its step."""

    target: float
    multiplier: int


@dataclass(frozen=True)
class Drain:
    """Reservoir drain scenario."""

    multiplier: int


@dataclass(frozen=True)
class Scenarios:
    """Parameters of the scenarios. The unsafe scenario has none."""

    overheat: Excursion
    overpressure: Excursion
    overspeed: Excursion
    drain: Drain


@dataclass(frozen=True)
class Parameters:
    """A complete, validated set of simulation parameters."""

    transitions: Table
    sensors: Sensors
    smoothing: Smoothing
    correlation: Correlation
    rest: Rest
    rotation: Rotation
    reservoir: Reservoir
    scenarios: Scenarios


# --- SCHEMA -----------------------------------------------------------------
# Leaves have a "type" (real, integer, real_range or integer_range), a label, a
# unit, bounds and a description. Groups have "fields". Sections have a title,
# a description and "fields". Bounds of ranges apply to each element.


def _leaf(
    label: str,
    description: str,
    minimum: float,
    maximum: float,
    *,
    unit: str | None = None,
    type: str = "real",
    exclusive_minimum: bool = False,
    nullable: bool = False,
) -> dict[str, Any]:
    return {
        "label": label,
        "description": description,
        "unit": unit,
        "type": type,
        "minimum": minimum,
        "maximum": maximum,
        "exclusive_minimum": exclusive_minimum,
        "nullable": nullable,
    }


def _group(label: str, fields_: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"label": label, "fields": fields_}


def _section(title: str, description: str, fields_: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "description": description, "fields": fields_}


_STATUS_NAMES = {
    Status.RUNNING: "operação",
    Status.IDLE: "ociosa",
    Status.FAILURE: "falha",
    Status.MAINTENANCE: "manutenção",
}


def _transitions_schema() -> dict[str, Any]:
    rows: dict[str, dict[str, Any]] = {}
    for status in Status:
        targets: dict[str, dict[str, Any]] = {}
        for target in (status, *ALLOWED[status]):
            if target == status:
                label = f"Permanecer em {status.value}"
                description = (
                    f"Probabilidade, a cada ciclo, de a máquina continuar em "
                    f"{_STATUS_NAMES[status]}."
                )
            else:
                label = f"{status.value} para {target.value}"
                description = (
                    f"Probabilidade, a cada ciclo, de a máquina passar de "
                    f"{_STATUS_NAMES[status]} para {_STATUS_NAMES[target]}."
                )
            targets[target.value] = _leaf(label, description, 0.0, 1.0)
        rows[status.value] = _group(f"Saindo de {status.value}", targets)
    return _section(
        "Transições de estado",
        "Probabilidade de cada mudança do estado da máquina a cada ciclo. "
        "Cada linha deve somar 1.",
        rows,
    )


_SENSOR_NAMES = {
    "S01": "da temperatura",
    "S02": "da pressão",
    "S03": "da vibração",
    "S07": "da potência",
    "S08": "da umidade",
    "S09": "da rotação",
    "S10": "do nível do reservatório",
}
# Sensors whose starting value may be null, meaning the correlation target.
_FOLLOWS_ROTATION = ("S01", "S03", "S07")


def _sensors_schema() -> dict[str, Any]:
    entries: dict[str, dict[str, Any]] = {}
    for identifier, name in _SENSOR_NAMES.items():
        specification = SENSORS[identifier]
        kind = "integer" if specification.datatype == "int" else "real"
        entries[identifier] = _group(
            f"Sensor {identifier}",
            {
                "step": _leaf(
                    f"Passo máximo {name}",
                    "Maior variação do valor em um ciclo, o que limita a velocidade do "
                    "passeio aleatório.",
                    0,
                    specification.maximum - specification.minimum,
                    unit=specification.unit,
                    type=kind,
                    exclusive_minimum=True,
                ),
                "initial": _leaf(
                    f"Valor inicial {name}",
                    "Valor da primeira leitura antes de qualquer variação"
                    + (
                        "; nulo usa o alvo da correlação com a rotação."
                        if identifier in _FOLLOWS_ROTATION
                        else "."
                    ),
                    specification.minimum,
                    specification.maximum,
                    unit=specification.unit,
                    type=kind,
                    nullable=identifier in _FOLLOWS_ROTATION,
                ),
            },
        )
    return _section(
        "Sensores",
        "Passo máximo por ciclo e valor inicial de cada sensor que varia por passeio aleatório.",
        entries,
    )


def _correlation_schema() -> dict[str, Any]:
    rotation = SENSORS["S09"]
    lines = {}
    for key, identifier, name in (
        ("temperature", "S01", "temperatura"),
        ("vibration", "S03", "vibração"),
        ("power", "S07", "potência"),
    ):
        specification = SENSORS[identifier]
        lines[key] = _group(
            name.capitalize(),
            {
                "base": _leaf(
                    f"Base da {name}",
                    f"Valor-alvo da {name} com a máquina parada (rotação zero).",
                    specification.minimum,
                    specification.maximum,
                    unit=specification.unit,
                ),
                "slope": _leaf(
                    f"Inclinação da {name}",
                    f"Quanto o alvo da {name} sobe a cada RPM de rotação.",
                    0.0,
                    (specification.maximum - specification.minimum) / rotation.maximum,
                    unit=f"{specification.unit}/RPM",
                ),
            },
        )
    section = _section(
        "Correlação",
        "Temperatura, vibração e potência buscam um alvo que cresce linearmente com a rotação.",
        lines,
    )
    section["constraints"] = [
        "O alvo de cada correlação deve ficar dentro da faixa do sensor em toda a faixa de rotação."
    ]
    return section


def _build_schema() -> dict[str, dict[str, Any]]:
    rotation = SENSORS["S09"]
    reservoir = SENSORS["S10"]
    pressure = SENSORS["S02"]
    humidity = SENSORS["S08"]
    temperature = SENSORS["S01"]
    return {
        "transitions": _transitions_schema(),
        "sensors": _sensors_schema(),
        "smoothing": _section(
            "Suavização",
            "Como os valores seguem seus alvos e quanto ruído carregam em cada ciclo.",
            {
                "follow": _leaf(
                    "Fração de aproximação",
                    "Parte da distância até o alvo percorrida por ciclo pelos sensores "
                    "ligados à rotação.",
                    0.0,
                    1.0,
                ),
                "rest": _leaf(
                    "Velocidade de aproximação do repouso",
                    "Parte da distância até os valores da seção Repouso percorrida por "
                    "ciclo pela pressão e pela umidade.",
                    0.0,
                    1.0,
                ),
                "noise": _leaf(
                    "Ruído",
                    "Amplitude do ruído por ciclo, como fração do passo do sensor.",
                    0.0,
                    1.0,
                ),
            },
        ),
        "correlation": _correlation_schema(),
        "rest": _section(
            "Repouso",
            "Valores para os quais a pressão e a umidade tendem quando nenhum cenário "
            "está ativo.",
            {
                "pressure": _leaf(
                    "Pressão de repouso",
                    "Valor para o qual a pressão tende lentamente.",
                    pressure.minimum,
                    pressure.maximum,
                    unit=pressure.unit,
                ),
                "humidity": _leaf(
                    "Umidade de repouso",
                    "Valor para o qual a umidade tende lentamente.",
                    humidity.minimum,
                    humidity.maximum,
                    unit=humidity.unit,
                ),
            },
        ),
        "rotation": _section(
            "Rotação",
            "Rotação-alvo da máquina em operação e os picos ocasionais.",
            {
                "band": _leaf(
                    "Faixa normal",
                    "Mínimo e máximo da rotação-alvo em operação normal.",
                    rotation.minimum,
                    rotation.maximum,
                    unit=rotation.unit,
                    type="integer_range",
                ),
                "wander": _leaf(
                    "Variação do alvo",
                    "Maior mudança da rotação-alvo por ciclo dentro da faixa normal.",
                    0.0,
                    float(rotation.maximum),
                    unit=rotation.unit,
                ),
                "spike": _group(
                    "Pico",
                    {
                        "chance": _leaf(
                            "Probabilidade de pico",
                            "Chance, a cada ciclo, de começar um pico de rotação.",
                            0.0,
                            1.0,
                        ),
                        "cycles": _leaf(
                            "Duração do pico",
                            "Número de ciclos em que a rotação-alvo fica no valor do pico.",
                            0,
                            1000,
                            unit="ciclos",
                            type="integer",
                            exclusive_minimum=True,
                        ),
                        "target": _leaf(
                            "Rotação do pico",
                            "Rotação-alvo durante um pico.",
                            rotation.minimum,
                            rotation.maximum,
                            unit=rotation.unit,
                            type="integer",
                        ),
                    },
                ),
            },
        ),
        "reservoir": _section(
            "Reservatório",
            "Quando a bomba liga e desliga e como o nível do reservatório oscila.",
            {
                "refill_above": _leaf(
                    "Nível para desligar a bomba",
                    "Nível em que a bomba desliga e o reservatório volta a esvaziar.",
                    reservoir.minimum,
                    reservoir.maximum,
                    unit=reservoir.unit,
                ),
                "refill_below": _leaf(
                    "Faixa para ligar a bomba",
                    "Mínimo e máximo do nível em que a bomba liga; um valor é sorteado "
                    "nessa faixa a cada ciclo de esvaziamento.",
                    reservoir.minimum,
                    reservoir.maximum,
                    unit=reservoir.unit,
                    type="real_range",
                ),
                "initial_refill_below": _leaf(
                    "Nível inicial para ligar a bomba",
                    "Nível em que a bomba liga no primeiro ciclo de esvaziamento.",
                    reservoir.minimum,
                    reservoir.maximum,
                    unit=reservoir.unit,
                ),
            },
        ),
        "scenarios": _section(
            "Cenários",
            "Alvo e velocidade com que cada cenário de alerta empurra os sensores.",
            {
                "overheat": _group(
                    "Superaquecimento",
                    {
                        "target": _leaf(
                            "Temperatura-alvo",
                            "Temperatura que o cenário busca.",
                            temperature.minimum,
                            temperature.maximum,
                            unit=temperature.unit,
                        ),
                        "multiplier": _leaf(
                            "Multiplicador do passo",
                            "Quantas vezes o passo da temperatura é permitido no cenário.",
                            0,
                            100,
                            type="integer",
                            exclusive_minimum=True,
                        ),
                    },
                ),
                "overpressure": _group(
                    "Sobrepressão",
                    {
                        "target": _leaf(
                            "Pressão-alvo",
                            "Pressão que o cenário busca.",
                            pressure.minimum,
                            pressure.maximum,
                            unit=pressure.unit,
                        ),
                        "multiplier": _leaf(
                            "Multiplicador do passo",
                            "Quantas vezes o passo da pressão é permitido no cenário.",
                            0,
                            100,
                            type="integer",
                            exclusive_minimum=True,
                        ),
                    },
                ),
                "overspeed": _group(
                    "Sobrerrotação",
                    {
                        "target": _leaf(
                            "Rotação-alvo",
                            "Rotação que o cenário busca.",
                            rotation.minimum,
                            rotation.maximum,
                            unit=rotation.unit,
                            type="integer",
                        ),
                        "multiplier": _leaf(
                            "Multiplicador do passo",
                            "Quantas vezes o passo da rotação é permitido no cenário.",
                            0,
                            100,
                            type="integer",
                            exclusive_minimum=True,
                        ),
                    },
                ),
                "drain": _group(
                    "Esvaziamento",
                    {
                        "multiplier": _leaf(
                            "Multiplicador do passo",
                            "Quantas vezes o passo do nível cai por ciclo no cenário.",
                            0,
                            100,
                            type="integer",
                            exclusive_minimum=True,
                        ),
                    },
                ),
            },
        ),
    }


SCHEMA: dict[str, dict[str, Any]] = _build_schema()


# --- Validation ---------------------------------------------------------------


def _number(path: str, value: object, leaf: Mapping[str, Any], integer: bool) -> float | int:
    """Check one number against the bounds of its schema leaf and return it."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{path}: must be a number, got {value!r}")
    if integer:
        if not isinstance(value, int):
            raise ValueError(f"{path}: must be an integer, got {value!r}")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{path}: must be finite, got {value!r}")
    minimum, maximum = leaf["minimum"], leaf["maximum"]
    if leaf["exclusive_minimum"] and value <= minimum:
        raise ValueError(f"{path}: must be greater than {minimum}, got {value!r}")
    if value < minimum or value > maximum:
        raise ValueError(f"{path}: must be between {minimum} and {maximum}, got {value!r}")
    return value if integer else float(value)


def _value(path: str, value: object, leaf: Mapping[str, Any]) -> Any:
    kind = leaf["type"]
    if value is None:
        if leaf["nullable"]:
            return None
        raise ValueError(f"{path}: must be a number, got None")
    if kind in ("real", "integer"):
        return _number(path, value, leaf, kind == "integer")
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{path}: must be a list of two numbers [minimum, maximum]")
    integer = kind == "integer_range"
    low, high = (_number(f"{path}[{i}]", item, leaf, integer) for i, item in enumerate(value))
    if low > high:
        raise ValueError(f"{path}: minimum must not exceed maximum, got [{low}, {high}]")
    return (low, high)


def _walk(path: str, data: object, node_fields: Mapping[str, Any]) -> dict[str, Any]:
    """Check a mapping against schema fields (exact keys) and return the checked values."""
    if not isinstance(data, Mapping):
        raise ValueError(f"{path}: must be a mapping")
    for key in data:
        if key not in node_fields:
            raise ValueError(f"{path}.{key}: unknown field")
    result: dict[str, Any] = {}
    for key, node in node_fields.items():
        child = f"{path}.{key}"
        if key not in data:
            raise ValueError(f"{child}: is required")
        if "fields" in node:
            result[key] = _walk(child, data[key], node["fields"])
        else:
            result[key] = _value(child, data[key], node)
    return result


def _status(name: object, path: str) -> Status:
    try:
        return Status(name)
    except ValueError:
        raise ValueError(f"{path}: is not a known status") from None


def validate_transitions(data: Mapping[str, Mapping[str, float]], path: str = "transitions") -> Table:
    """Check transition probabilities and return them as a Table.

    The input has the JSON shape: status names as keys. It is not modified.
    Rules:
    - All four statuses must have a row.
    - A row may only contain the status itself and the statuses in ALLOWED.
      Any other key is rejected, even with value 0.
    - Targets missing from a row get probability 0.0.
    - Each value is a real number (not a bool) in [0, 1].
    - Each row sums to 1 within 1e-6.

    Raises ValueError with a message that starts with the path of the field.
    """
    if not isinstance(data, Mapping):
        raise ValueError(f"{path}: must be a mapping of status to row")
    rows: dict[Status, Mapping[str, float]] = {}
    for key, row in data.items():
        status = _status(key, f"{path}.{key}")
        if not isinstance(row, Mapping):
            raise ValueError(f"{path}.{status.value}: must be a mapping of status to probability")
        rows[status] = row
    missing = [status.value for status in Status if status not in rows]
    if missing:
        raise ValueError(f"{path}: missing rows: {', '.join(missing)}")

    table: Table = {}
    for status in Status:
        permitted = (status, *ALLOWED[status])
        result: dict[Status, float] = {target: 0.0 for target in permitted}
        for key, value in rows[status].items():
            field = f"{path}.{status.value}.{key}"
            target = _status(key, field)
            if target not in permitted:
                raise ValueError(f"{field}: transition is not allowed")
            leaf = SCHEMA["transitions"]["fields"][status.value]["fields"][target.value]
            result[target] = _number(field, value, leaf, False)
        total = sum(result.values())
        if abs(total - 1.0) > _TOLERANCE:
            raise ValueError(
                f"{path}.{status.value}: probabilities must sum to 1, got {total}"
            )
        table[status] = result
    return table


def serialize_transitions(table: Table) -> dict[str, dict[str, float]]:
    """Return the table with plain string keys, ready for JSON."""
    return {
        status.value: {target.value: probability for target, probability in row.items()}
        for status, row in table.items()
    }


# Correlation line -> sensor whose range the target base + slope * rotation must respect.
_CORRELATED = {"temperature": "S01", "vibration": "S03", "power": "S07"}


def _check_correlation(lines: Mapping[str, Mapping[str, float]]) -> None:
    """Reject a line whose target leaves the range of its sensor for some rotation.

    The target is linear in the rotation and the slope is never negative, so the
    target is lowest at the minimum rotation and highest at the maximum rotation.
    Checking those two ends covers every rotation in between.
    """
    rotation = SENSORS["S09"]
    for name, identifier in _CORRELATED.items():
        specification = SENSORS[identifier]
        line = lines[name]
        low = line["base"] + line["slope"] * rotation.minimum
        high = line["base"] + line["slope"] * rotation.maximum
        if low < specification.minimum or high > specification.maximum:
            raise ValueError(
                f"correlation.{name}: target must stay between {float(specification.minimum)} "
                f"and {float(specification.maximum)} for rotation {rotation.minimum} to "
                f"{rotation.maximum}, got {low} to {high}"
            )


def validate(data: Mapping[str, Any]) -> Parameters:
    """Check all sections and return them as Parameters.

    Every section and field is required and unknown ones are rejected. Numbers
    must be finite reals (integers where the schema says so, never booleans) and
    inside the bounds of SCHEMA. Each correlation target must also stay inside the
    range of its sensor for every rotation. The input is not modified.

    Raises ValueError with a message that starts with the dotted field path.
    """
    if not isinstance(data, Mapping):
        raise ValueError("parameters: must be a mapping of section to data")
    for key in data:
        if key not in SECTIONS:
            raise ValueError(f"{key}: unknown section")
    for section in SECTIONS:
        if section not in data:
            raise ValueError(f"{section}: section is required")

    transitions = validate_transitions(data["transitions"])
    checked = {
        section: _walk(section, data[section], SCHEMA[section]["fields"])
        for section in SECTIONS[1:]
    }
    _check_correlation(checked["correlation"])
    rotation = checked["rotation"]
    scenarios = checked["scenarios"]
    return Parameters(
        transitions=transitions,
        sensors=Sensors(**{key: SensorTuning(**value) for key, value in checked["sensors"].items()}),
        smoothing=Smoothing(**checked["smoothing"]),
        correlation=Correlation(
            **{key: Line(**value) for key, value in checked["correlation"].items()}
        ),
        rest=Rest(**checked["rest"]),
        rotation=Rotation(
            band=rotation["band"], wander=rotation["wander"], spike=Spike(**rotation["spike"])
        ),
        reservoir=Reservoir(**checked["reservoir"]),
        scenarios=Scenarios(
            overheat=Excursion(**scenarios["overheat"]),
            overpressure=Excursion(**scenarios["overpressure"]),
            overspeed=Excursion(**scenarios["overspeed"]),
            drain=Drain(**scenarios["drain"]),
        ),
    )


def _to_data(value: Any) -> Any:
    if is_dataclass(value):
        return {field.name: _to_data(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, tuple):
        return [_to_data(item) for item in value]
    return value


def serialize(parameters: Parameters) -> dict[str, Any]:
    """Return the parameters in the JSON shape. The result passes validate."""
    data: dict[str, Any] = {"transitions": serialize_transitions(parameters.transitions)}
    for section in SECTIONS[1:]:
        data[section] = _to_data(getattr(parameters, section))
    return data


def replace(parameters: Parameters, section: str, data: Any) -> Parameters:
    """Return the parameters with one section swapped for data, validating the whole set.

    Raises ValueError for an unknown section or if the result is invalid.
    """
    if section not in SECTIONS:
        raise ValueError(f"{section}: unknown section")
    merged = serialize(parameters)
    merged[section] = data
    return validate(merged)


def load(path: str | os.PathLike) -> Parameters:
    """Read a JSON file with the parameters and return them validated.

    Raises FileNotFoundError if the file does not exist, and ValueError
    (mentioning the path) if the JSON is invalid or the data fails validate.
    """
    with open(path, encoding="utf-8") as file:
        text = file.read()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: invalid JSON: {error}") from error
    try:
        return validate(data)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
