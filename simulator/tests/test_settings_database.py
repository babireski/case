"""Example-based tests for the MongoDB source of simulator.settings.

They use mongomock, an injected clock and a temporary copy of the parameters file.
"""
from __future__ import annotations

import copy
import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import mongomock
import pytest
from pymongo.errors import ServerSelectionTimeoutError

from shared import parameters as parameters_module
from shared.parameters import SECTIONS
from simulator.settings import PARAMETERS_ID, SETTINGS_COLLECTION, Settings
from simulator.writer import database_name

REPOSITORY_FILE = Path(__file__).resolve().parents[2] / "config" / "parameters.json"
LOGGER_NAME = "simulator.settings"
URI = "mongodb://localhost:27017/telemetry_test"
INTERVAL = 5.0
SEED_TIME = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)

# One valid edit per section of the document.
EDITS: dict[str, Any] = {
    "transitions": lambda data: data["transitions"]["RUNNING"].update(
        {"RUNNING": 0.97, "IDLE": 0.028}),
    "sensors": lambda data: data["sensors"]["S01"].update({"step": 6.0}),
    "smoothing": lambda data: data["smoothing"].update({"follow": 0.2}),
    "correlation": lambda data: data["correlation"]["temperature"].update({"base": 41.0}),
    "rest": lambda data: data["rest"].update({"pressure": 101.0}),
    "rotation": lambda data: data["rotation"].update({"wander": 200}),
    "reservoir": lambda data: data["reservoir"].update({"refill_above": 85.0}),
    "scenarios": lambda data: data["scenarios"]["overheat"].update({"multiplier": 4}),
}


class Clock:
    """Controllable replacement of the monotonic clock."""

    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float = INTERVAL) -> None:
        self.value += seconds


@pytest.fixture
def path(tmp_path: Path) -> Path:
    """A private copy of the repository parameters file."""
    target = tmp_path / "parameters.json"
    shutil.copyfile(REPOSITORY_FILE, target)
    return target


@pytest.fixture
def client() -> mongomock.MongoClient:
    return mongomock.MongoClient()


@pytest.fixture
def collection(client: mongomock.MongoClient) -> Any:
    return client[database_name(URI)][SETTINGS_COLLECTION]


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def make(path: Path, client: mongomock.MongoClient, clock: Clock):
    """Build Settings on the file, the fake database and the fake clock."""
    created: list[Settings] = []

    def build(**overrides: Any) -> Settings:
        options: dict[str, Any] = dict(
            uri=URI,
            client_factory=lambda uri: client,
            clock=clock,
            now=lambda: SEED_TIME,
            poll_interval=INTERVAL,
        )
        options.update(overrides)
        settings = Settings(path, **options)
        created.append(settings)
        return settings

    yield build
    for settings in created:
        settings.close()


def file_data(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def edited(data: dict, section: str) -> dict:
    result = copy.deepcopy(data)
    EDITS[section](result)
    return result


def store(collection: Any, data: dict) -> None:
    """Replace the parameters of the document, as the API would."""
    collection.update_one({"_id": PARAMETERS_ID}, {"$set": {"parameters": data}}, upsert=True)


def messages(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelname == level]


# --- Seeding ------------------------------------------------------------------


def test_edits_cover_every_section() -> None:
    assert set(EDITS) == set(SECTIONS)


def test_empty_database_receives_the_seed_from_the_file(
    make, path: Path, collection: Any
) -> None:
    settings = make()
    document = collection.find_one({"_id": PARAMETERS_ID})
    assert document["parameters"] == parameters_module.serialize(parameters_module.load(path))
    assert document["updated_at"] == SEED_TIME.replace(tzinfo=None)
    assert settings.parameters == parameters_module.load(path)
    assert collection.count_documents({}) == 1


def test_existing_document_is_not_overwritten(make, path: Path, collection: Any) -> None:
    data = edited(file_data(path), "smoothing")
    collection.insert_one({"_id": PARAMETERS_ID, "parameters": data, "updated_at": SEED_TIME})
    settings = make()
    assert settings.parameters == parameters_module.validate(data)
    assert settings.parameters != parameters_module.load(path)
    document = collection.find_one({"_id": PARAMETERS_ID})
    assert document["parameters"] == data
    assert document["updated_at"] == SEED_TIME.replace(tzinfo=None)


def test_file_changes_after_the_seed_are_ignored(
    make, path: Path, clock: Clock, collection: Any
) -> None:
    settings = make()
    seeded = settings.parameters
    path.write_text(json.dumps(edited(file_data(path), "rest")), encoding="utf-8")
    for _ in range(3):
        clock.advance()
        assert settings.current() == seeded
    assert collection.find_one({"_id": PARAMETERS_ID})["parameters"] == (
        parameters_module.serialize(seeded)
    )


# --- Reading changes ----------------------------------------------------------


@pytest.mark.parametrize("section", SECTIONS)
def test_change_in_any_section_applies_on_the_next_poll(
    section: str, make, path: Path, clock: Clock, collection: Any
) -> None:
    settings = make()
    before = settings.parameters
    data = edited(file_data(path), section)
    store(collection, data)
    clock.advance()
    after = settings.current()
    assert after == parameters_module.validate(data)
    assert getattr(after, section) != getattr(before, section)
    for other in SECTIONS:
        if other != section:
            assert getattr(after, other) == getattr(before, other)


def test_change_is_not_read_before_the_poll_interval(
    make, path: Path, clock: Clock, collection: Any
) -> None:
    settings = make()
    before = settings.parameters
    store(collection, edited(file_data(path), "smoothing"))
    clock.advance(INTERVAL - 0.1)
    assert settings.current() == before
    clock.advance(0.1)
    assert settings.current() != before


# --- Failures -----------------------------------------------------------------


class DownClient:
    """Client whose every database access fails."""

    def __getitem__(self, name: str) -> Any:
        raise ServerSelectionTimeoutError("database is down")

    def close(self) -> None:
        pass


def test_database_down_at_creation_keeps_the_file(
    make, path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    settings = make(client_factory=lambda uri: DownClient())
    assert settings.parameters == parameters_module.load(path)
    assert len(messages(caplog, "ERROR")) == 1


def test_database_going_down_keeps_the_last_version_and_logs_once(
    make, path: Path, client: mongomock.MongoClient, clock: Clock, collection: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A client that stops working after it was created, as a lost connection.
    class Flaky:
        down = False

        def __getitem__(self, name: str) -> Any:
            if self.down:
                raise ServerSelectionTimeoutError("database is down")
            return client[name]

        def close(self) -> None:
            pass

    flaky = Flaky()
    settings = make(client_factory=lambda uri: flaky)
    store(collection, edited(file_data(path), "smoothing"))
    clock.advance()
    last = settings.current()
    assert last != parameters_module.load(path)

    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    caplog.clear()
    flaky.down = True
    for _ in range(3):
        clock.advance()
        assert settings.current() == last
    assert len(messages(caplog, "ERROR")) == 1
    assert "MongoDB unavailable" in messages(caplog, "ERROR")[0]

    caplog.clear()
    flaky.down = False
    store(collection, edited(file_data(path), "rest"))
    clock.advance()
    assert settings.current() == parameters_module.validate(edited(file_data(path), "rest"))
    assert "settings document is readable again" in messages(caplog, "INFO")


def test_invalid_document_keeps_the_last_version_and_logs_once(
    make, path: Path, clock: Clock, collection: Any, caplog: pytest.LogCaptureFixture
) -> None:
    settings = make()
    last = settings.parameters
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    caplog.clear()
    broken = file_data(path)
    broken["smoothing"]["follow"] = 2.0
    store(collection, broken)
    for _ in range(3):
        clock.advance()
        assert settings.current() == last
    errors = messages(caplog, "ERROR")
    assert len(errors) == 1
    assert "invalid parameters document" in errors[0]

    good = edited(file_data(path), "smoothing")
    store(collection, good)
    clock.advance()
    assert settings.current() == parameters_module.validate(good)


def test_document_without_parameters_keeps_the_last_version(
    make, clock: Clock, collection: Any, caplog: pytest.LogCaptureFixture
) -> None:
    settings = make()
    last = settings.parameters
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    caplog.clear()
    collection.replace_one({"_id": PARAMETERS_ID}, {"_id": PARAMETERS_ID})
    clock.advance()
    assert settings.current() == last
    assert len(messages(caplog, "ERROR")) == 1


def test_deleted_document_is_seeded_again_with_the_last_version(
    make, path: Path, clock: Clock, collection: Any
) -> None:
    settings = make()
    data = edited(file_data(path), "smoothing")
    store(collection, data)
    clock.advance()
    last = settings.current()
    collection.delete_one({"_id": PARAMETERS_ID})
    clock.advance()
    assert settings.current() == last
    assert collection.find_one({"_id": PARAMETERS_ID})["parameters"] == (
        parameters_module.serialize(last)
    )
