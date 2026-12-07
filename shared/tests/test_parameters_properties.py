"""Property-based tests for shared.parameters.validate across all sections.

Strategies are built from SCHEMA, so they follow the bounds and types it declares.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from shared.parameters import SCHEMA, SECTIONS, serialize, validate
from shared.sensors import Status
from shared.transitions import ALLOWED

SETTINGS = settings(
    max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow]
)

Path = tuple[str, ...]


# --- Schema walking -------------------------------------------------------------


def _walk(node_fields: dict[str, Any], prefix: Path = ()) -> tuple[list, list]:
    """Return (leaves, containers): (path, leaf) pairs and the paths of groups."""
    leaves: list[tuple[Path, dict[str, Any]]] = []
    containers: list[Path] = []
    for key, node in node_fields.items():
        path = (*prefix, key)
        if "fields" in node:
            containers.append(path)
            inner_leaves, inner_containers = _walk(node["fields"], path)
            leaves += inner_leaves
            containers += inner_containers
        else:
            leaves.append((path, node))
    return leaves, containers


LEAVES: list[tuple[Path, dict[str, Any]]] = []
CONTAINERS: list[Path] = []
for _section in SECTIONS[1:]:
    _leaves, _containers = _walk(SCHEMA[_section]["fields"], (_section,))
    LEAVES += _leaves
    CONTAINERS += [(_section,), *_containers]


def dotted(path: Path) -> str:
    return ".".join(path)


def _get(data: dict[str, Any], path: Path) -> Any:
    for key in path:
        data = data[key]
    return data


def _set(data: dict[str, Any], path: Path, value: Any) -> None:
    _get(data, path[:-1])[path[-1]] = value


# --- Valid generation -----------------------------------------------------------


def _integer_bounds(leaf: dict[str, Any]) -> tuple[int, int]:
    low = math.floor(leaf["minimum"]) + 1 if leaf["exclusive_minimum"] else math.ceil(leaf["minimum"])
    return low, math.floor(leaf["maximum"])


def _real(leaf: dict[str, Any]) -> st.SearchStrategy[float]:
    return st.floats(
        min_value=float(leaf["minimum"]),
        max_value=float(leaf["maximum"]),
        exclude_min=leaf["exclusive_minimum"],
        allow_nan=False,
        allow_infinity=False,
    )


def _scalar(leaf: dict[str, Any], integer: bool) -> st.SearchStrategy[Any]:
    if integer:
        low, high = _integer_bounds(leaf)
        return st.integers(low, high)
    return _real(leaf)


def leaf_strategy(leaf: dict[str, Any]) -> st.SearchStrategy[Any]:
    """A strategy producing values the schema accepts for this leaf."""
    kind = leaf["type"]
    if kind in ("real", "integer"):
        strategy = _scalar(leaf, kind == "integer")
        return st.one_of(st.none(), strategy) if leaf["nullable"] else strategy
    item = _scalar(leaf, kind == "integer_range")
    return st.tuples(item, item).map(lambda pair: sorted(pair))


def _fields_strategy(node_fields: dict[str, Any]) -> st.SearchStrategy[dict[str, Any]]:
    return st.fixed_dictionaries(
        {
            key: _fields_strategy(node["fields"]) if "fields" in node else leaf_strategy(node)
            for key, node in node_fields.items()
        }
    )


@st.composite
def _transitions(draw) -> dict[str, dict[str, float]]:
    table: dict[str, dict[str, float]] = {}
    for status in Status:
        targets = (status, *ALLOWED[status])
        weights = draw(
            st.lists(
                st.floats(0.0, 1.0, allow_nan=False),
                min_size=len(targets),
                max_size=len(targets),
            ).filter(lambda values: sum(values) > 1e-3)
        )
        total = sum(weights)
        table[status.value] = {t.value: w / total for t, w in zip(targets, weights)}
    return table


MAXIMUM_ROTATION = 3600


def _slope_limit(base: float, maximum: float) -> float:
    """Largest slope whose target stays at or below maximum at the top rotation."""
    limit = (maximum - base) / MAXIMUM_ROTATION
    while base + limit * MAXIMUM_ROTATION > maximum:
        limit = math.nextafter(limit, 0.0)
    return max(limit, 0.0)


@st.composite
def _correlation_line(draw, line: dict[str, Any]) -> dict[str, float]:
    """A line whose target stays inside the sensor range for every rotation."""
    base_leaf, slope_leaf = line["fields"]["base"], line["fields"]["slope"]
    base = draw(_real(base_leaf))
    slope = draw(
        st.floats(
            0.0,
            min(float(slope_leaf["maximum"]), _slope_limit(base, float(base_leaf["maximum"]))),
            allow_nan=False,
        )
    )
    return {"base": base, "slope": slope}


@st.composite
def _correlation(draw) -> dict[str, Any]:
    fields = SCHEMA["correlation"]["fields"]
    return {key: draw(_correlation_line(line)) for key, line in fields.items()}


@st.composite
def valid_sets(draw) -> dict[str, Any]:
    """A complete, JSON-shaped parameter document within all bounds and rules."""
    data: dict[str, Any] = {"transitions": draw(_transitions())}
    for section in SECTIONS[1:]:
        if section == "correlation":
            data[section] = draw(_correlation())
        else:
            data[section] = draw(_fields_strategy(SCHEMA[section]["fields"]))
    return data


def _assert_error(error: pytest.ExceptionInfo, path: str) -> None:
    assert str(error.value).startswith(path), f"{str(error.value)!r} does not start with {path!r}"


# --- Valid sets -----------------------------------------------------------------


@SETTINGS
@given(valid_sets())
def test_valid_set_is_accepted_and_round_trips(data):
    """A set within the bounds validates, is not mutated, and survives serialize/JSON/validate."""
    snapshot = copy.deepcopy(data)
    parameters = validate(data)
    assert data == snapshot
    reloaded = validate(json.loads(json.dumps(serialize(parameters))))
    assert reloaded == parameters


# --- Invalid sets ---------------------------------------------------------------


@SETTINGS
@given(valid_sets(), st.sampled_from(LEAVES))
def test_missing_field_is_rejected(data, chosen):
    """Deleting one field raises ValueError that starts with its dotted path."""
    path, _ = chosen
    del _get(data, path[:-1])[path[-1]]
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, dotted(path))


@SETTINGS
@given(valid_sets(), st.sampled_from(CONTAINERS), st.text(max_size=8))
def test_unknown_field_is_rejected(data, container, name):
    """An extra key in a section or group raises ValueError starting with parent.key."""
    fields = _get(data, container)
    if name in fields:
        name += "_extra"
    fields[name] = 1.0
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, dotted((*container, name)))


@SETTINGS
@given(valid_sets(), st.text(max_size=8))
def test_unknown_section_is_rejected(data, name):
    """An extra top-level key raises ValueError starting with its name."""
    if name in SECTIONS:
        name += "_extra"
    data[name] = {}
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, name)


@SETTINGS
@given(valid_sets(), st.sampled_from(SECTIONS))
def test_missing_section_is_rejected(data, section):
    """Removing a section raises ValueError starting with the section name."""
    del data[section]
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, section)


@st.composite
def _wrong_type(draw) -> tuple[Path, Any]:
    path, leaf = draw(st.sampled_from(LEAVES))
    options: list[st.SearchStrategy[Any]] = [
        st.text(max_size=6),
        st.booleans(),
        st.just({}),
    ]
    if leaf["type"] in ("real_range", "integer_range"):
        options.append(st.lists(st.just(1), max_size=5).filter(lambda value: len(value) != 2))
    else:
        options.append(st.lists(st.integers(), max_size=3))
    if leaf["type"] == "integer":
        options.append(st.floats(0.0, 1000.0, allow_nan=False).filter(lambda v: v != int(v)))
    if not leaf["nullable"]:
        options.append(st.none())
    return path, draw(st.one_of(options))


@SETTINGS
@given(valid_sets(), _wrong_type())
def test_wrong_type_is_rejected(data, chosen):
    """A value of the wrong type raises ValueError starting with the field path."""
    path, value = chosen
    _set(data, path, value)
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, dotted(path))


@st.composite
def _out_of_range(draw) -> tuple[Path, Any, str]:
    """A leaf, a value just outside its bounds and the expected error path."""
    path, leaf = draw(st.sampled_from(LEAVES))
    kind = leaf["type"]
    integer = kind in ("integer", "integer_range")
    exclusive = leaf["exclusive_minimum"]
    side = draw(st.sampled_from(["below", "above", "above"] if not exclusive else ["below", "above"]))
    if integer:
        low, high = _integer_bounds(leaf)
        if side == "below":
            value = math.floor(leaf["minimum"]) - draw(st.integers(0 if exclusive else 1, 5))
        else:
            value = high + draw(st.integers(1, 5))
    elif side == "below":
        value = leaf["minimum"] - draw(st.floats(0.0 if exclusive else 1e-3, 1e3))
        if not exclusive and not value < leaf["minimum"]:
            value = leaf["minimum"] - 1.0
    else:
        value = leaf["maximum"] + draw(st.floats(1e-3, 1e3))
    if not integer and draw(st.integers(0, 9)) == 0:
        value = draw(st.sampled_from([float("nan"), float("inf"), float("-inf")]))
    if kind.endswith("_range"):
        index = draw(st.integers(0, 1))
        return path, (index, value), f"{dotted(path)}[{index}]"
    return path, value, dotted(path)


@SETTINGS
@given(valid_sets(), _out_of_range())
def test_out_of_range_value_is_rejected(data, chosen):
    """A value just outside the bounds raises ValueError starting with the field path."""
    path, value, expected = chosen
    if isinstance(value, tuple):
        index, element = value
        pair = list(_get(data, path))
        pair[index] = element
        value = pair
    _set(data, path, value)
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, expected)


@st.composite
def _line_leaving_the_range(draw) -> tuple[str, dict[str, float]]:
    """A line with bounded fields whose target exceeds the sensor maximum at top rotation.

    The base and slope bounds keep the low end inside the range, so the high end is
    the only one that can be crossed by fields that pass their own checks.
    """
    name = draw(st.sampled_from(sorted(SCHEMA["correlation"]["fields"])))
    line = SCHEMA["correlation"]["fields"][name]
    maximum = float(line["fields"]["base"]["maximum"])
    minimum = float(line["fields"]["base"]["minimum"])
    # Upper half of the range, so the slopes that overshoot are never a sliver.
    base = draw(st.floats((minimum + maximum) / 2, maximum, allow_nan=False))
    slope = draw(
        st.floats(
            _slope_limit(base, maximum),
            float(line["fields"]["slope"]["maximum"]),
            allow_nan=False,
        ).filter(lambda value: base + value * MAXIMUM_ROTATION > maximum)
    )
    return name, {"base": base, "slope": slope}


@SETTINGS
@given(valid_sets(), _line_leaving_the_range())
def test_correlation_line_leaving_the_range_is_rejected(data, chosen):
    """A target above the sensor maximum at top rotation raises ValueError with the line path."""
    name, line = chosen
    data["correlation"][name] = line
    with pytest.raises(ValueError) as error:
        validate(data)
    _assert_error(error, f"correlation.{name}: target must stay between")
