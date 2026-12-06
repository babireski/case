"""Example-based tests for simulator.settings, using a temporary copy of the parameters file."""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

import pytest

from shared import parameters as parameters_module
from simulator.settings import Settings

REPOSITORY_FILE = Path(__file__).resolve().parents[2] / "config" / "parameters.json"
LOGGER_NAME = "simulator.settings"
ONE_SECOND = 1_000_000_000


@pytest.fixture
def path(tmp_path: Path) -> Path:
    """A private copy of the repository parameters file."""
    target = tmp_path / "parameters.json"
    shutil.copyfile(REPOSITORY_FILE, target)
    return target


@pytest.fixture
def settings(path: Path, caplog: pytest.LogCaptureFixture) -> Settings:
    """Settings created from the copy, with the creation logs discarded."""
    result = Settings(path)
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    caplog.clear()
    return result


def read_data(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, data: dict) -> None:
    """Write the data and move the modification time one second forward.

    Moving the time by hand gives the file a new signature even when the file
    system has coarse timestamps.
    """
    before = path.stat().st_mtime_ns if path.exists() else 0
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    after = before + ONE_SECOND
    os.utime(path, ns=(after, after))


def records(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelname == level]


# --- Creation -----------------------------------------------------------------


def test_valid_file_is_loaded(path: Path) -> None:
    settings = Settings(path)
    assert settings.parameters == parameters_module.load(path)
    assert settings.current() == settings.parameters


def test_missing_file_raises_on_creation(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        Settings(tmp_path / "absent.json")


def test_invalid_json_raises_on_creation(path: Path) -> None:
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        Settings(path)


def test_invalid_parameters_raise_on_creation(path: Path) -> None:
    data = read_data(path)
    data["smoothing"]["follow"] = 2.0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="smoothing.follow"):
        Settings(path)


# --- Unchanged file -----------------------------------------------------------


def test_unchanged_file_returns_the_same_object_without_logging(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    first = settings.current()
    assert settings.current() is first
    assert first is settings.parameters
    assert caplog.records == []


# --- Reload of a saved change in every section -------------------------------


def edit_transitions(data: dict) -> None:
    data["transitions"]["RUNNING"] = {"RUNNING": 0.97, "IDLE": 0.028, "FAILURE": 0.002}


def edit_sensors(data: dict) -> None:
    data["sensors"]["S02"]["step"] = 3.0


def edit_smoothing(data: dict) -> None:
    data["smoothing"]["follow"] = 0.2


def edit_correlation(data: dict) -> None:
    data["correlation"]["temperature"]["base"] = 41.0


def edit_rest(data: dict) -> None:
    data["rest"]["pressure"] = 101.0


def edit_rotation(data: dict) -> None:
    data["rotation"]["wander"] = 160


def edit_reservoir(data: dict) -> None:
    data["reservoir"]["refill_above"] = 95.0


def edit_scenarios(data: dict) -> None:
    data["scenarios"]["overheat"]["multiplier"] = 4


@pytest.mark.parametrize(
    "section, edit",
    [
        ("transitions", edit_transitions),
        ("sensors", edit_sensors),
        ("smoothing", edit_smoothing),
        ("correlation", edit_correlation),
        ("rest", edit_rest),
        ("rotation", edit_rotation),
        ("reservoir", edit_reservoir),
        ("scenarios", edit_scenarios),
    ],
)
def test_saved_change_is_reloaded(
    section: str, edit, path: Path, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    previous = settings.parameters
    data = read_data(path)
    edit(data)
    save(path, data)

    current = settings.current()

    assert current == parameters_module.validate(data)
    assert getattr(current, section) != getattr(previous, section)
    assert current is settings.parameters
    assert len(records(caplog, "INFO")) == 1
    assert "parameters reloaded" in records(caplog, "INFO")[0]

    # A second call without a new save neither reloads nor logs.
    caplog.clear()
    assert settings.current() is current
    assert caplog.records == []


# --- Invalid saves ------------------------------------------------------------


def test_invalid_json_keeps_previous_parameters_and_logs_once(
    path: Path, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    previous = settings.parameters
    path.write_text("{not json", encoding="utf-8")
    os.utime(path, ns=(ONE_SECOND, ONE_SECOND))

    assert settings.current() is previous
    errors = records(caplog, "ERROR")
    assert len(errors) == 1
    assert "invalid JSON" in errors[0]

    caplog.clear()
    assert settings.current() is previous
    assert caplog.records == []


def test_invalid_value_keeps_previous_parameters_and_logs_once(
    path: Path, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    previous = settings.parameters
    data = read_data(path)
    data["transitions"]["RUNNING"]["MAINTENANCE"] = 0.0
    save(path, data)

    assert settings.current() is previous
    errors = records(caplog, "ERROR")
    assert len(errors) == 1
    assert "transitions.RUNNING.MAINTENANCE" in errors[0]

    caplog.clear()
    assert settings.current() is previous
    assert caplog.records == []


def test_valid_save_after_invalid_save_recovers(
    path: Path, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    previous = settings.parameters
    path.write_text("{not json", encoding="utf-8")
    os.utime(path, ns=(ONE_SECOND, ONE_SECOND))
    assert settings.current() is previous

    data = read_data(REPOSITORY_FILE)
    edit_smoothing(data)
    save(path, data)
    caplog.clear()

    current = settings.current()
    assert current == parameters_module.validate(data)
    assert current != previous
    assert records(caplog, "ERROR") == []
    assert len(records(caplog, "INFO")) == 1
    assert "parameters reloaded" in records(caplog, "INFO")[0]


# --- Briefly missing file -----------------------------------------------------


def test_missing_file_keeps_previous_parameters_and_warns_once(
    path: Path, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    previous = settings.parameters
    original = path.stat().st_mtime_ns
    path.unlink()

    assert settings.current() is previous
    assert settings.current() is previous
    assert len(records(caplog, "WARNING")) == 1

    data = read_data(REPOSITORY_FILE)
    edit_rest(data)
    path.write_text(json.dumps(data), encoding="utf-8")
    os.utime(path, ns=(original + ONE_SECOND, original + ONE_SECOND))
    caplog.clear()

    current = settings.current()
    assert current == parameters_module.validate(data)
    assert len(records(caplog, "INFO")) == 1
    assert records(caplog, "WARNING") == []


# --- Signature ----------------------------------------------------------------


def test_same_size_edit_with_new_modification_time_is_detected(
    path: Path, settings: Settings
) -> None:
    text = path.read_text(encoding="utf-8")
    edited = text.replace('"follow": 0.1,', '"follow": 0.2,')
    assert len(edited) == len(text) and edited != text
    original = path.stat().st_mtime_ns
    path.write_text(edited, encoding="utf-8")
    os.utime(path, ns=(original + ONE_SECOND, original + ONE_SECOND))

    assert settings.current().smoothing.follow == 0.2


def test_same_signature_is_not_reloaded(path: Path, settings: Settings) -> None:
    previous = settings.parameters
    text = path.read_text(encoding="utf-8")
    edited = text.replace('"follow": 0.1,', '"follow": 0.2,')
    assert len(edited) == len(text) and edited != text
    original = path.stat().st_mtime_ns
    path.write_text(edited, encoding="utf-8")
    os.utime(path, ns=(original, original))

    assert settings.current() is previous
    assert settings.current().smoothing.follow == 0.1


def test_injected_loader_is_not_called_while_signature_is_stable(path: Path) -> None:
    calls: list[Path] = []

    def loader(file: Path):
        calls.append(file)
        return parameters_module.load(file)

    settings = Settings(path, loader=loader)
    settings.current()
    settings.current()
    assert len(calls) == 1
