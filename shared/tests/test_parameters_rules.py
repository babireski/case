"""Example-based unit tests for shared.parameters: validate, replace, serialize and load."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from shared.parameters import SCHEMA, SECTIONS, load, replace, serialize, validate

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "parameters.json"


def repository_data() -> dict:
    """Return a fresh copy of the repository parameters as plain data."""
    with open(CONFIG_PATH, encoding="utf-8") as file:
        return json.load(file)


def set_path(data: dict, path: str, value) -> dict:
    """Set the value at a dotted path, creating the key if needed, and return data."""
    *parents, last = path.split(".")
    node = data
    for key in parents:
        node = node[key]
    node[last] = value
    return data


def delete_path(data: dict, path: str) -> dict:
    """Delete the key at a dotted path and return data."""
    *parents, last = path.split(".")
    node = data
    for key in parents:
        node = node[key]
        assert isinstance(node, dict)
    del node[last]
    return data


def assert_rejected(data: dict, path: str) -> None:
    """validate raises ValueError and the message starts with the dotted path."""
    with pytest.raises(ValueError) as error:
        validate(data)
    assert str(error.value).startswith(path), str(error.value)


# --- The repository file -------------------------------------------------------


def test_repository_parameters_are_accepted():
    """The repository config/parameters.json passes validate and load."""
    parameters = validate(repository_data())
    assert load(CONFIG_PATH) == parameters


def test_validate_does_not_modify_input():
    """validate leaves its input untouched."""
    data = repository_data()
    snapshot = copy.deepcopy(data)
    validate(data)
    assert data == snapshot


def test_null_initial_is_accepted_only_where_nullable():
    """A null initial value is fine for S01 and rejected for S02."""
    assert validate(repository_data()).sensors.S01.initial is None
    assert_rejected(set_path(repository_data(), "sensors.S02.initial", None), "sensors.S02.initial")


# --- Missing field ---------------------------------------------------------------

MISSING = [
    "sensors.S01.step",
    "sensors.S09.initial",
    "smoothing.follow",
    "correlation.temperature.base",
    "correlation.power.slope",
    "rest.pressure",
    "rotation.band",
    "rotation.spike.chance",
    "reservoir.refill_above",
    "reservoir.initial_refill_below",
    "scenarios.overheat.target",
    "scenarios.drain.multiplier",
    "sensors.S10",
    "scenarios.overspeed",
]


@pytest.mark.parametrize("path", MISSING, ids=lambda path: f"missing-{path}")
def test_missing_field_is_rejected(path):
    """Removing any field raises ValueError that names the field."""
    assert_rejected(delete_path(repository_data(), path), path)


def test_missing_transition_target_breaks_the_row_sum():
    """Dropping a target from a transition row leaves a sum below 1."""
    data = delete_path(repository_data(), "transitions.RUNNING.FAILURE")
    assert_rejected(data, "transitions.RUNNING")


def test_missing_transition_row_is_rejected():
    """A transitions mapping without one of the four statuses is rejected."""
    data = delete_path(repository_data(), "transitions.MAINTENANCE")
    with pytest.raises(ValueError, match=r"^transitions: missing rows: MAINTENANCE"):
        validate(data)


def test_missing_section_is_rejected():
    """Every section is required, and the message names it."""
    for section in SECTIONS:
        assert_rejected(delete_path(repository_data(), section), section)


# --- Unknown field -----------------------------------------------------------------

UNKNOWN = [
    "sensors.S01.bogus",
    "sensors.S99",
    "smoothing.bogus",
    "correlation.bogus",
    "correlation.temperature.bogus",
    "rest.bogus",
    "rotation.bogus",
    "rotation.spike.bogus",
    "reservoir.bogus",
    "scenarios.bogus",
    "scenarios.overheat.bogus",
    "scenarios.drain.target",
]


@pytest.mark.parametrize("path", UNKNOWN, ids=lambda path: f"unknown-{path}")
def test_unknown_field_is_rejected(path):
    """Adding a field the schema does not know raises ValueError that names it."""
    assert_rejected(set_path(repository_data(), path, 1), path)


def test_unknown_status_in_transitions_is_rejected():
    """A status name outside the four known ones is rejected with its path."""
    data = set_path(repository_data(), "transitions.BOGUS", {"BOGUS": 1.0})
    assert_rejected(data, "transitions.BOGUS")


def test_unknown_target_status_in_a_row_is_rejected():
    """A target that is not a status is rejected with its path."""
    data = set_path(repository_data(), "transitions.IDLE.BOGUS", 0.0)
    assert_rejected(data, "transitions.IDLE.BOGUS")


def test_unknown_section_is_rejected():
    """A top-level section outside SECTIONS is rejected."""
    data = set_path(repository_data(), "bogus", {})
    with pytest.raises(ValueError, match=r"^bogus: unknown section"):
        validate(data)


# --- Wrong type ------------------------------------------------------------------

WRONG_TYPE = [
    ("sensors.S01.step", "5"),
    ("sensors.S02.initial", True),
    ("sensors.S09.step", 80.5),
    ("smoothing.follow", "0.1"),
    ("smoothing.noise", True),
    ("correlation.temperature.base", "40"),
    ("correlation.vibration.slope", None),
    ("rest.pressure", "100"),
    ("rest.humidity", [60.0]),
    ("rotation.wander", False),
    ("rotation.spike.cycles", 10.5),
    ("rotation.spike.target", "3400"),
    ("rotation.band", 1500),
    ("rotation.band", [1500]),
    ("rotation.band", [1500.5, 3000]),
    ("reservoir.refill_above", "90"),
    ("reservoir.refill_below", [10.0, "25.0"]),
    ("scenarios.overheat.target", "950"),
    ("scenarios.overheat.multiplier", 3.5),
    ("scenarios.drain.multiplier", True),
    ("transitions.RUNNING.RUNNING", "0.98"),
    ("transitions.IDLE.IDLE", True),
]


@pytest.mark.parametrize(
    ("path", "value"), WRONG_TYPE, ids=lambda parameter: str(parameter)
)
def test_wrong_type_is_rejected(path, value):
    """A value of the wrong type raises ValueError that names the field."""
    assert_rejected(set_path(repository_data(), path, value), path)


@pytest.mark.parametrize("section", SECTIONS[1:])
def test_section_that_is_not_a_mapping_is_rejected(section):
    """A section given as a number raises ValueError that names the section."""
    assert_rejected(set_path(repository_data(), section, 5), section)


def test_transitions_that_is_not_a_mapping_is_rejected():
    """The transitions section must be a mapping of status to row."""
    assert_rejected(set_path(repository_data(), "transitions", 5), "transitions")


def test_transition_row_that_is_not_a_mapping_is_rejected():
    """A transition row must be a mapping."""
    assert_rejected(set_path(repository_data(), "transitions.IDLE", 1.0), "transitions.IDLE")


def test_parameters_that_are_not_a_mapping_are_rejected():
    """The whole document must be a mapping."""
    with pytest.raises(ValueError, match=r"^parameters:"):
        validate([])


# --- Out of range ------------------------------------------------------------------

OUT_OF_RANGE = [
    ("sensors.S01.step", -1.0, "sensors.S01.step"),
    ("sensors.S01.step", 0, "sensors.S01.step"),
    ("sensors.S01.initial", 5000.0, "sensors.S01.initial"),
    ("sensors.S02.initial", -1.0, "sensors.S02.initial"),
    ("sensors.S09.step", 4000, "sensors.S09.step"),
    ("sensors.S10.initial", 101.0, "sensors.S10.initial"),
    ("smoothing.follow", 1.5, "smoothing.follow"),
    ("smoothing.rest", -0.1, "smoothing.rest"),
    ("smoothing.noise", 2.0, "smoothing.noise"),
    ("correlation.temperature.base", 5.0, "correlation.temperature.base"),
    ("correlation.vibration.base", 1.5, "correlation.vibration.base"),
    ("correlation.power.slope", -0.01, "correlation.power.slope"),
    ("rest.pressure", 300.0, "rest.pressure"),
    ("rest.humidity", 10.0, "rest.humidity"),
    ("rotation.band", [3000, 1500], "rotation.band"),
    ("rotation.band", [-1, 3000], "rotation.band[0]"),
    ("rotation.band", [1500, 4000], "rotation.band[1]"),
    ("rotation.wander", -1.0, "rotation.wander"),
    ("rotation.spike.chance", 1.5, "rotation.spike.chance"),
    ("rotation.spike.cycles", 0, "rotation.spike.cycles"),
    ("rotation.spike.target", 4000, "rotation.spike.target"),
    ("reservoir.refill_above", 150.0, "reservoir.refill_above"),
    ("reservoir.refill_below", [25.0, 10.0], "reservoir.refill_below"),
    ("reservoir.refill_below", [-5.0, 10.0], "reservoir.refill_below[0]"),
    ("reservoir.initial_refill_below", -1.0, "reservoir.initial_refill_below"),
    ("scenarios.overheat.target", 1200.0, "scenarios.overheat.target"),
    ("scenarios.overheat.multiplier", 0, "scenarios.overheat.multiplier"),
    ("scenarios.overpressure.target", 300.0, "scenarios.overpressure.target"),
    ("scenarios.overspeed.target", 5000, "scenarios.overspeed.target"),
    ("scenarios.overspeed.multiplier", 101, "scenarios.overspeed.multiplier"),
    ("scenarios.drain.multiplier", -2, "scenarios.drain.multiplier"),
    ("transitions.RUNNING.IDLE", 1.5, "transitions.RUNNING.IDLE"),
    ("transitions.IDLE.RUNNING", -0.2, "transitions.IDLE.RUNNING"),
]


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    OUT_OF_RANGE,
    ids=lambda parameter: str(parameter),
)
def test_out_of_range_is_rejected(path, value, expected):
    """A value outside the bounds raises ValueError that starts with the field path."""
    assert_rejected(set_path(repository_data(), path, value), expected)


def test_non_finite_number_is_rejected():
    """NaN and infinity are not valid parameters."""
    assert_rejected(set_path(repository_data(), "smoothing.follow", float("nan")), "smoothing.follow")
    assert_rejected(set_path(repository_data(), "rest.pressure", float("inf")), "rest.pressure")


def test_bounds_are_inclusive_except_exclusive_minimum():
    """Values on the bounds pass, and a step of zero does not."""
    data = set_path(repository_data(), "smoothing.follow", 1.0)
    set_path(data, "smoothing.rest", 0.0)
    validate(data)
    assert_rejected(set_path(repository_data(), "sensors.S01.step", 0.0), "sensors.S01.step")


# --- Transitions -------------------------------------------------------------------


def test_disallowed_transition_is_rejected():
    """RUNNING to MAINTENANCE is not allowed, even with probability 0."""
    data = repository_data()
    data["transitions"]["RUNNING"]["MAINTENANCE"] = 0.0
    with pytest.raises(ValueError, match=r"^transitions\.RUNNING\.MAINTENANCE: .*not allowed"):
        validate(data)


@pytest.mark.parametrize("status", ["RUNNING", "IDLE", "FAILURE", "MAINTENANCE"])
def test_row_that_does_not_sum_to_one_is_rejected(status):
    """Each row must sum to 1, and the message names the row."""
    data = repository_data()
    row = data["transitions"][status]
    row[status] = row[status] - 0.05
    with pytest.raises(ValueError, match=rf"^transitions\.{status}: .*sum to 1"):
        validate(data)


def test_row_sum_within_tolerance_is_accepted():
    """A rounding error below 1e-6 in a row is tolerated."""
    data = repository_data()
    data["transitions"]["IDLE"]["IDLE"] += 1e-8
    validate(data)


def test_omitted_zero_target_defaults_to_zero():
    """A row that leaves out an allowed target with probability 0 is valid."""
    data = repository_data()
    data["transitions"]["RUNNING"] = {"RUNNING": 0.98, "IDLE": 0.02}
    parameters = validate(data)
    assert sum(parameters.transitions[next(iter(parameters.transitions))].values()) == pytest.approx(1.0)


# --- Round trip --------------------------------------------------------------------


def test_serialize_round_trips_through_json():
    """serialize output survives JSON and validates to an equal Parameters."""
    parameters = validate(repository_data())
    text = json.dumps(serialize(parameters))
    assert validate(json.loads(text)) == parameters


# --- replace -----------------------------------------------------------------------


@pytest.mark.parametrize("section", SECTIONS)
def test_replace_with_same_data_changes_nothing(section):
    """Replacing a section with its own data returns an equal Parameters."""
    parameters = validate(repository_data())
    assert replace(parameters, section, serialize(parameters)[section]) == parameters


def test_replace_swaps_only_the_given_section():
    """The named section changes and every other section stays equal."""
    parameters = validate(repository_data())
    smoothing = {"follow": 0.5, "rest": 0.05, "noise": 0.1}
    result = replace(parameters, "smoothing", smoothing)
    assert result.smoothing.follow == 0.5
    assert result.smoothing != parameters.smoothing
    for section in SECTIONS:
        if section != "smoothing":
            assert getattr(result, section) == getattr(parameters, section)
    assert parameters.smoothing.follow == 0.1


def test_replace_transitions_section():
    """The transitions section can be replaced too."""
    parameters = validate(repository_data())
    transitions = serialize(parameters)["transitions"]
    transitions["IDLE"] = {"IDLE": 0.5, "RUNNING": 0.5}
    result = replace(parameters, "transitions", transitions)
    assert result.transitions != parameters.transitions
    assert result.sensors == parameters.sensors


def test_replace_rejects_unknown_section():
    """An unknown section name raises ValueError that names it."""
    parameters = validate(repository_data())
    with pytest.raises(ValueError, match=r"^bogus: unknown section"):
        replace(parameters, "bogus", {})


def test_replace_rejects_invalid_data_with_path():
    """Invalid data for a section raises ValueError with the field path."""
    parameters = validate(repository_data())
    with pytest.raises(ValueError, match=r"^smoothing\.follow:"):
        replace(parameters, "smoothing", {"follow": 2.0, "rest": 0.02, "noise": 0.3})
    with pytest.raises(ValueError, match=r"^scenarios\.overheat\.target:"):
        replace(
            parameters,
            "scenarios",
            {**serialize(parameters)["scenarios"], "overheat": {"target": 1200.0, "multiplier": 3}},
        )
    with pytest.raises(ValueError, match=r"^rest: must be a mapping"):
        replace(parameters, "rest", 5)


# --- load --------------------------------------------------------------------------


def test_load_missing_file_raises_file_not_found(tmp_path):
    """A path that does not exist raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        load(tmp_path / "missing.json")


def test_load_invalid_json_mentions_the_path(tmp_path):
    """Text that is not JSON raises ValueError that mentions the file path."""
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError) as error:
        load(path)
    assert str(path) in str(error.value)
    assert "invalid JSON" in str(error.value)


def test_load_invalid_data_mentions_path_and_field(tmp_path):
    """Valid JSON that fails validation names both the file and the field."""
    path = tmp_path / "invalid.json"
    data = set_path(repository_data(), "smoothing.follow", 2.0)
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError) as error:
        load(path)
    message = str(error.value)
    assert message.startswith(str(path))
    assert "smoothing.follow" in message


def test_load_reads_a_written_copy(tmp_path):
    """A copy of the repository file loads to the same Parameters."""
    path = tmp_path / "copy.json"
    path.write_text(json.dumps(repository_data()), encoding="utf-8")
    assert load(path) == validate(repository_data())


# --- SCHEMA ------------------------------------------------------------------------


def leaves(node: dict, path: str = ""):
    """Yield (path, leaf) for every leaf below a schema node."""
    for key, child in node["fields"].items():
        child_path = f"{path}.{key}" if path else key
        if "fields" in child:
            yield from leaves(child, child_path)
        else:
            yield child_path, child


def test_schema_has_every_section_in_order():
    """SCHEMA has one entry per section, in the order of SECTIONS."""
    assert tuple(SCHEMA) == SECTIONS


@pytest.mark.parametrize("section", SECTIONS)
def test_schema_section_has_title_and_description(section):
    """Each section has a non-empty title, description and fields."""
    entry = SCHEMA[section]
    assert entry["title"]
    assert entry["description"]
    assert entry["fields"]


@pytest.mark.parametrize("section", SECTIONS)
def test_schema_leaves_are_fully_described(section):
    """Each leaf has label, unit key, bounds and description."""
    found = list(leaves(SCHEMA[section]))
    assert found
    for path, leaf in found:
        for key in ("label", "unit", "minimum", "maximum", "description"):
            assert key in leaf, f"{section}.{path}: missing {key}"
        assert leaf["label"], f"{section}.{path}: empty label"
        assert leaf["description"], f"{section}.{path}: empty description"
        assert leaf["minimum"] <= leaf["maximum"], f"{section}.{path}: inverted bounds"


def test_schema_matches_repository_document():
    """Every field in the repository JSON has a leaf in SCHEMA and vice versa."""

    def paths(data: dict, prefix: str = "") -> set[str]:
        result = set()
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                result |= paths(value, path)
            else:
                result.add(path)
        return result

    expected = paths(repository_data())
    actual = {f"{section}.{path}" for section in SECTIONS for path, _ in leaves(SCHEMA[section])}
    assert actual == expected


# --- Correlation targets inside the sensor range ---------------------------------

LINE_OUT_OF_RANGE = [
    ("temperature", {"base": 800.0, "slope": 0.1}, "correlation.temperature: target"),
    ("temperature", {"base": 10.0, "slope": 0.1}, "correlation.temperature.base"),
    ("vibration", {"base": 0.5, "slope": 0.00015}, "correlation.vibration: target"),
    ("power", {"base": 100.0, "slope": 0.03}, "correlation.power: target"),
]


@pytest.mark.parametrize(
    ("name", "line", "expected"), LINE_OUT_OF_RANGE, ids=lambda parameter: str(parameter)
)
def test_correlation_line_leaving_the_sensor_range_is_rejected(name, line, expected):
    """A target that leaves the sensor range at either rotation end is rejected."""
    data = repository_data()
    data["correlation"][name] = line
    assert_rejected(data, expected)


def test_correlation_error_message_reports_range_and_ends():
    """The message gives the sensor range, the rotation range and the target ends."""
    data = repository_data()
    data["correlation"]["temperature"] = {"base": 800.0, "slope": 0.1}
    with pytest.raises(ValueError) as error:
        validate(data)
    assert str(error.value) == (
        "correlation.temperature: target must stay between 20.0 and 1000.0 "
        "for rotation 0 to 3600, got 800.0 to 1160.0"
    )


def test_correlation_line_exactly_at_the_maximum_is_accepted():
    """A target that reaches the sensor maximum at 3600 RPM is valid."""
    data = repository_data()
    # Binary-exact slopes keep slope * 3600 free of rounding error.
    data["correlation"]["temperature"] = {"base": 100.0, "slope": 0.25}
    data["correlation"]["power"] = {"base": 37.5, "slope": 0.03125}
    data["correlation"]["vibration"] = {"base": 1.0, "slope": 0.0}
    validate(data)


def test_field_error_comes_before_the_correlation_rule():
    """A field out of bounds is reported even if the line is also out of range."""
    data = set_path(repository_data(), "correlation.temperature.slope", 5.0)
    assert_rejected(data, "correlation.temperature.slope")


def test_replace_rejects_correlation_line_out_of_range():
    """replace validates the whole set, so the cross-section rule applies."""
    parameters = validate(repository_data())
    correlation = serialize(parameters)["correlation"]
    correlation["power"] = {"base": 100.0, "slope": 0.03}
    with pytest.raises(ValueError, match=r"^correlation\.power: target must stay between"):
        replace(parameters, "correlation", correlation)


def test_schema_lists_the_correlation_constraint():
    """The correlation section carries its cross-field rule as text for the dashboard."""
    constraints = SCHEMA["correlation"]["constraints"]
    assert constraints
    assert all(isinstance(text, str) and text for text in constraints)
