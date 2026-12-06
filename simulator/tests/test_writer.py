"""Example-based tests for simulator.writer, with a simulated MongoDB."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import mongomock
import pytest
from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError

from shared.alerts import Level
from simulator.engine import Reading
from simulator.writer import (
    DEFAULT_COLLECTION,
    INITIAL_DELAY,
    MAXIMUM_DELAY,
    Writer,
    database_name,
)

URI = "mongodb://localhost:27017/telemetry"
MOMENT = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def make_readings(count: int = 3) -> list[Reading]:
    """Return a few readings with a mix of value types and levels."""
    readings = [
        Reading("S01", 61.5, MOMENT, Level.NORMAL),
        Reading("S05", [1.0, 2.0, 3.0], MOMENT, Level.WARNING),
        Reading("S06", True, MOMENT, Level.CRITICAL),
    ]
    return readings[:count]


class Clock:
    """A clock that only moves when the test says so."""

    def __init__(self) -> None:
        self.time = 0.0

    def __call__(self) -> float:
        return self.time


class FakeServer:
    """A MongoDB server backed by mongomock that can be switched to fail.

    attempts counts the times a collection was asked for, that is, the times the
    writer really touched the database.
    """

    def __init__(self) -> None:
        self.failure: Exception | None = None
        self.factory_failure: Exception | None = None
        self.store = mongomock.MongoClient()
        self.factory_calls = 0
        self.attempts = 0

    def wipe(self) -> None:
        """Forget all data and indexes, as a server restarted without its volume."""
        self.store = mongomock.MongoClient()

    def stored(self, collection: str = DEFAULT_COLLECTION) -> list[dict]:
        return list(self.store["telemetry"][collection].find({}, {"_id": 0}))

    def index_keys(self, collection: str = DEFAULT_COLLECTION) -> list[list[tuple]]:
        information = self.store["telemetry"][collection].index_information()
        return [list(value["key"]) for name, value in information.items() if name != "_id_"]

    def factory(self, uri: str) -> FakeClient:
        self.factory_calls += 1
        if self.factory_failure is not None:
            raise self.factory_failure
        return FakeClient(self)


class FakeClient:
    def __init__(self, server: FakeServer) -> None:
        self._server = server
        self.closed = False

    def __getitem__(self, name: str) -> FakeDatabase:
        return FakeDatabase(self._server, name)

    def close(self) -> None:
        self.closed = True


class FakeDatabase:
    def __init__(self, server: FakeServer, name: str) -> None:
        self._server = server
        self._name = name

    def __getitem__(self, name: str) -> FakeCollection:
        self._server.attempts += 1
        return FakeCollection(self._server, self._name, name)


class FakeCollection:
    def __init__(self, server: FakeServer, database: str, name: str) -> None:
        self._server = server
        self._collection = server.store[database][name]

    def _check(self) -> None:
        if self._server.failure is not None:
            raise self._server.failure

    def create_index(self, keys, **options):
        self._check()
        return self._collection.create_index(keys, **options)

    def insert_many(self, documents, **options):
        self._check()
        return self._collection.insert_many(documents, **options)


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def writer(server: FakeServer, clock: Clock) -> Writer:
    return Writer(URI, client_factory=server.factory, clock=clock)


def error_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.levelno >= logging.ERROR]


# Healthy writes -------------------------------------------------------------


def test_healthy_write_stores_documents_with_every_field() -> None:
    client = mongomock.MongoClient()
    writer = Writer(URI, client_factory=lambda uri: client)
    assert writer.write(make_readings()) is True
    stored = list(client["telemetry"][DEFAULT_COLLECTION].find({}, {"_id": 0}))
    # The client returns naive UTC datetimes unless it is told to be timezone aware.
    expected = [
        {**reading.to_document(), "timestamp": MOMENT.replace(tzinfo=None)}
        for reading in make_readings()
    ]
    assert stored == expected
    assert [set(document) for document in stored] == [
        {"identifier", "value", "timestamp", "level"}
    ] * 3
    assert [document["level"] for document in stored] == [
        level.value for level in (Level.NORMAL, Level.WARNING, Level.CRITICAL)
    ]


def test_healthy_write_creates_both_indexes() -> None:
    client = mongomock.MongoClient()
    writer = Writer(URI, client_factory=lambda uri: client)
    writer.write(make_readings())
    information = client["telemetry"][DEFAULT_COLLECTION].index_information()
    keys = [list(value["key"]) for name, value in information.items() if name != "_id_"]
    assert [("identifier", 1), ("timestamp", -1)] in keys
    assert [("level", 1), ("timestamp", -1)] in keys


def test_successive_writes_accumulate(writer: Writer, server: FakeServer) -> None:
    assert writer.write(make_readings(2)) is True
    assert writer.write(make_readings(3)) is True
    assert len(server.stored()) == 5


def test_empty_cycle_is_a_success(writer: Writer, server: FakeServer) -> None:
    assert writer.write([]) is True
    assert server.stored() == []


def test_custom_collection_name(server: FakeServer, clock: Clock) -> None:
    writer = Writer(URI, collection="other", client_factory=server.factory, clock=clock)
    writer.write(make_readings(1))
    assert len(server.stored("other")) == 1
    assert server.stored() == []


# database_name --------------------------------------------------------------


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("mongodb://localhost:27017/factory", "factory"),
        ("mongodb://localhost:27017/factory/", "factory"),
        ("mongodb://localhost:27017", "telemetry"),
        ("mongodb://localhost:27017/", "telemetry"),
        ("mongodb://localhost:27017/factory?retryWrites=true&w=majority", "factory"),
        ("mongodb://localhost:27017/?retryWrites=true", "telemetry"),
        ("mongodb://user:secret@host:27017/factory", "factory"),
    ],
)
def test_database_name(uri: str, expected: str) -> None:
    assert database_name(uri) == expected


# Construction ---------------------------------------------------------------


def test_constructor_does_not_connect(server: FakeServer, clock: Clock) -> None:
    Writer(URI, client_factory=server.factory, clock=clock)
    assert server.factory_calls == 0


def test_constructor_works_with_the_database_down(server: FakeServer, clock: Clock) -> None:
    server.factory_failure = ServerSelectionTimeoutError("no server")
    writer = Writer(URI, client_factory=server.factory, clock=clock)
    assert writer.delay == INITIAL_DELAY
    assert server.factory_calls == 0


# Failures -------------------------------------------------------------------


@pytest.mark.parametrize("error", [AutoReconnect("connection lost"),
                                   ServerSelectionTimeoutError("no server")])
def test_failing_collection_returns_false_and_logs_one_error(
    error: Exception, writer: Writer, server: FakeServer, caplog: pytest.LogCaptureFixture
) -> None:
    server.failure = error
    with caplog.at_level(logging.DEBUG, logger="simulator.writer"):
        assert writer.write(make_readings()) is False
    records = error_records(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    assert type(error).__name__ in records[0].getMessage()
    assert records[0].exc_info is None
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("error", [AutoReconnect("connection lost"),
                                   ServerSelectionTimeoutError("no server")])
def test_failing_factory_returns_false_and_logs_one_error(
    error: Exception, writer: Writer, server: FakeServer, caplog: pytest.LogCaptureFixture
) -> None:
    server.factory_failure = error
    with caplog.at_level(logging.DEBUG, logger="simulator.writer"):
        assert writer.write(make_readings()) is False
    assert len(error_records(caplog)) == 1
    assert "Traceback" not in caplog.text


def test_index_creation_failure_is_handled_like_a_write_failure(
    writer: Writer, server: FakeServer, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    server.failure = AutoReconnect("lost during create_index")
    with caplog.at_level(logging.INFO, logger="simulator.writer"):
        assert writer.write(make_readings()) is False
    assert len(error_records(caplog)) == 1
    assert server.stored() == []
    # The index step failed, so after recovery both indexes must exist.
    server.failure = None
    clock.time += 100
    assert writer.write(make_readings()) is True
    assert len(server.index_keys()) == 2


def test_failure_drops_the_cycle_without_storing_anything(
    writer: Writer, server: FakeServer
) -> None:
    server.failure = AutoReconnect("lost")
    assert writer.write(make_readings()) is False
    assert server.stored() == []


def test_other_exceptions_are_not_swallowed(clock: Clock) -> None:
    def broken_factory(uri: str):
        raise RuntimeError("programming error")

    writer = Writer(URI, client_factory=broken_factory, clock=clock)
    with pytest.raises(RuntimeError):
        writer.write(make_readings())


# Backoff --------------------------------------------------------------------


def test_attempts_follow_the_backoff_schedule(
    writer: Writer, server: FakeServer, clock: Clock
) -> None:
    server.failure = AutoReconnect("down")
    attempt_times = []
    # Call the writer every half second for 45 seconds.
    for tick in range(0, 91):
        clock.time = tick / 2
        before = server.attempts
        assert writer.write(make_readings()) is False
        if server.attempts > before:
            attempt_times.append(clock.time)
    intervals = [later - earlier for earlier, later in zip(attempt_times, attempt_times[1:])]
    assert attempt_times[0] == 0
    assert intervals == [1, 2, 4, 8, 10, 10, 10]
    assert max(intervals) == MAXIMUM_DELAY


def test_calls_during_the_wait_do_not_touch_the_database(
    writer: Writer, server: FakeServer, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    server.failure = AutoReconnect("down")
    writer.write(make_readings())
    assert server.attempts == 1
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="simulator.writer"):
        for moment in (0.1, 0.5, 0.99):
            clock.time = moment
            assert writer.write(make_readings()) is False
    assert server.attempts == 1
    assert len(error_records(caplog)) == 0


def test_each_failed_attempt_logs_exactly_one_error(
    writer: Writer, server: FakeServer, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    server.failure = AutoReconnect("down")
    with caplog.at_level(logging.DEBUG, logger="simulator.writer"):
        for moment in (0, 0.5, 1, 2, 3, 3.5):
            clock.time = moment
            writer.write(make_readings())
    # Attempts happened at 0, 1 and 3.
    assert server.attempts == 3
    assert len(error_records(caplog)) == 3


def test_factory_is_retried_after_the_wait(
    writer: Writer, server: FakeServer, clock: Clock
) -> None:
    server.factory_failure = ServerSelectionTimeoutError("no server")
    writer.write(make_readings())
    clock.time = 0.5
    writer.write(make_readings())
    assert server.factory_calls == 1
    clock.time = 1
    writer.write(make_readings())
    assert server.factory_calls == 2


# Recovery -------------------------------------------------------------------


def test_recovery_resumes_writing_and_logs_restored_once(
    writer: Writer, server: FakeServer, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    server.failure = AutoReconnect("down")
    writer.write(make_readings())
    clock.time = 1
    writer.write(make_readings())
    assert writer.delay > INITIAL_DELAY

    server.failure = None
    clock.time = 3
    with caplog.at_level(logging.INFO, logger="simulator.writer"):
        assert writer.write(make_readings()) is True
        clock.time = 3.1
        assert writer.write(make_readings()) is True
    restored = [record for record in caplog.records if "restored" in record.getMessage()]
    assert len(restored) == 1
    assert restored[0].levelno == logging.INFO
    assert len(server.stored()) == 6
    assert writer.delay == INITIAL_DELAY


def test_failure_after_recovery_waits_one_second_again(
    writer: Writer, server: FakeServer, clock: Clock
) -> None:
    server.failure = AutoReconnect("down")
    writer.write(make_readings())
    clock.time = 1
    writer.write(make_readings())
    clock.time = 3
    writer.write(make_readings())  # The wait is now 4 s.

    server.failure = None
    clock.time = 7
    assert writer.write(make_readings()) is True

    server.failure = AutoReconnect("down again")
    clock.time = 8
    assert writer.write(make_readings()) is False
    attempts = server.attempts
    clock.time = 8.5
    writer.write(make_readings())
    assert server.attempts == attempts
    clock.time = 9
    writer.write(make_readings())
    assert server.attempts == attempts + 1


def test_indexes_are_created_again_after_a_reconnection(
    writer: Writer, server: FakeServer, clock: Clock
) -> None:
    assert writer.write(make_readings()) is True
    assert len(server.index_keys()) == 2

    server.failure = AutoReconnect("down")
    server.wipe()
    clock.time = 1
    assert writer.write(make_readings()) is False

    server.failure = None
    clock.time = 5
    assert writer.write(make_readings()) is True
    assert len(server.index_keys()) == 2
    assert len(server.stored()) == 3


# close ----------------------------------------------------------------------


def test_close_then_write_reconnects(writer: Writer, server: FakeServer) -> None:
    writer.write(make_readings())
    assert server.factory_calls == 1
    writer.close()
    assert writer.write(make_readings()) is True
    assert server.factory_calls == 2
    assert len(server.stored()) == 6


def test_close_closes_the_client(server: FakeServer, clock: Clock) -> None:
    clients = []

    def factory(uri: str) -> FakeClient:
        clients.append(server.factory(uri))
        return clients[-1]

    writer = Writer(URI, client_factory=factory, clock=clock)
    writer.write(make_readings())
    writer.close()
    assert clients[0].closed is True


def test_close_without_a_connection_is_harmless(writer: Writer) -> None:
    writer.close()
    writer.close()
