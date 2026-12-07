"""Example-based tests for simulator.cli: arguments, errors and the main loop."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest

from simulator import cli
from simulator.engine import Scenario
from simulator.settings import Settings

PARAMETERS_FILE = str(Path(__file__).resolve().parents[2] / "config" / "parameters.json")
FIXED_NOW = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
SENSORS_PER_CYCLE = 10


def parse(*arguments: str, **environment: str):
    return cli.parse_arguments(list(arguments), environment)


# parse_arguments ------------------------------------------------------------


def test_defaults() -> None:
    options = parse()
    assert options.scenarios == []
    assert options.interval == 1.0
    assert options.uri == cli.DEFAULT_URI
    assert options.parameters == cli.DEFAULT_PARAMETERS_FILE
    assert options.seed is None
    assert options.cycles is None


def test_repeated_and_comma_separated_scenarios_are_equal() -> None:
    repeated = parse("--scenario", "overheat", "--scenario", "unsafe")
    separated = parse("--scenario", "overheat,unsafe")
    assert repeated.scenarios == separated.scenarios == [Scenario.OVERHEAT, Scenario.UNSAFE]


def test_scenarios_are_unique_and_sorted() -> None:
    options = parse("--scenario", "unsafe,drain", "--scenario", "drain")
    assert options.scenarios == [Scenario.DRAIN, Scenario.UNSAFE]


def test_scenario_variable_is_used_without_flags() -> None:
    assert parse(SCENARIO="overspeed, drain").scenarios == [Scenario.DRAIN, Scenario.OVERSPEED]


def test_scenario_variable_is_ignored_with_flags() -> None:
    options = parse("--scenario", "overheat", SCENARIO="drain")
    assert options.scenarios == [Scenario.OVERHEAT]


def test_empty_scenario_variable_means_normal_mode() -> None:
    assert parse(SCENARIO="").scenarios == []


def test_unknown_scenario_in_flag_is_a_usage_error(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse("--scenario", "meltdown")
    assert exit_info.value.code == 2
    error = capsys.readouterr().err
    assert "meltdown" in error
    assert "--scenario" in error
    for scenario in Scenario:
        assert scenario.value in error


def test_unknown_scenario_in_a_list_is_a_usage_error(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse("--scenario", "overheat,meltdown")
    assert exit_info.value.code == 2
    assert "meltdown" in capsys.readouterr().err


def test_unknown_scenario_in_variable_is_a_usage_error(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse(SCENARIO="meltdown")
    assert exit_info.value.code == 2
    error = capsys.readouterr().err
    assert "SCENARIO variable" in error
    for scenario in Scenario:
        assert scenario.value in error


@pytest.mark.parametrize("value", ["0.99", "2.01", "0", "-1", "abc", ""])
def test_invalid_interval_flag_is_a_usage_error(value: str, capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse("--interval", value)
    assert exit_info.value.code == 2
    assert "--interval" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["1", "1.0", "1.5", "2", "2.0"])
def test_valid_interval_flag(value: str) -> None:
    assert parse("--interval", value).interval == float(value)


def test_invalid_interval_variable_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse(INTERVAL="5")
    assert exit_info.value.code == 2


def test_interval_variable_and_flag_precedence() -> None:
    assert parse(INTERVAL="1.2").interval == 1.2
    assert parse("--interval", "1.8", INTERVAL="1.2").interval == 1.8
    assert parse(INTERVAL="").interval == cli.DEFAULT_INTERVAL


def test_uri_variable_and_flag_precedence() -> None:
    assert parse(MONGO_URI="mongodb://variable/db").uri == "mongodb://variable/db"
    options = parse("--uri", "mongodb://flag/db", MONGO_URI="mongodb://variable/db")
    assert options.uri == "mongodb://flag/db"
    assert parse(MONGO_URI="").uri == cli.DEFAULT_URI


def test_parameters_variable_and_flag_precedence() -> None:
    assert parse(PARAMETERS_FILE="variable.json").parameters == "variable.json"
    options = parse("--parameters", "flag.json", PARAMETERS_FILE="variable.json")
    assert options.parameters == "flag.json"
    assert parse(PARAMETERS_FILE="").parameters == cli.DEFAULT_PARAMETERS_FILE


def test_seed_and_cycles_flags() -> None:
    options = parse("--seed", "7", "--cycles", "3")
    assert options.seed == 7
    assert options.cycles == 3


@pytest.mark.parametrize("value", ["0", "-2", "abc"])
def test_invalid_cycles_is_a_usage_error(value: str) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse("--cycles", value)
    assert exit_info.value.code == 2


def test_main_with_unknown_scenario_exits_with_code_two(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.delenv("SCENARIO", raising=False)
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--scenario", "meltdown"])
    assert exit_info.value.code == 2
    assert "meltdown" in capsys.readouterr().err


# mask_uri -------------------------------------------------------------------


def test_mask_uri_hides_the_password_only() -> None:
    assert cli.mask_uri("mongodb://user:secret@host:27017/db") == "mongodb://user:***@host:27017/db"
    assert cli.mask_uri("mongodb://host:27017/db") == "mongodb://host:27017/db"


# main -----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def file_only_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep these tests off MongoDB: Settings reads only the parameters file."""
    monkeypatch.setattr(
        cli, "Settings", lambda path, uri=None, **kwargs: Settings(path, **kwargs)
    )


@pytest.fixture
def quiet_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the host environment and the real signal handlers out of main."""
    for name in ("SCENARIO", "INTERVAL", "MONGO_URI", "PARAMETERS_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli.signal, "signal", lambda number, handler: None)


@pytest.mark.usefixtures("quiet_environment")
def test_main_with_a_missing_parameters_file_returns_one(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    missing = tmp_path / "missing.json"
    with caplog.at_level(logging.ERROR, logger="simulator.cli"):
        assert cli.main(["--parameters", str(missing)]) == 1
    assert "cannot load parameters" in caplog.text


@pytest.mark.usefixtures("quiet_environment")
@pytest.mark.parametrize("content", ["this is not json", "{}"])
def test_main_with_an_invalid_parameters_file_returns_one(
    content: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    invalid = tmp_path / "invalid.json"
    invalid.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.ERROR, logger="simulator.cli"):
        assert cli.main(["--parameters", str(invalid)]) == 1
    assert "cannot load parameters" in caplog.text


# run ------------------------------------------------------------------------


class FakeTime:
    """A clock and a sleep that move together; each write costs some time."""

    def __init__(self) -> None:
        self.time = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.time

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.time += seconds


class FakeWriter:
    """A writer that records what it receives and can fail on request."""

    def __init__(self, fake_time: FakeTime, work: float = 0.3) -> None:
        self.fake_time = fake_time
        self.work = work
        self.cycles: list[list] = []
        self.closed = 0
        self.results: dict[int, bool] = {}
        self.errors: dict[int, Exception] = {}
        self.close_error: Exception | None = None

    def write(self, readings) -> bool:
        number = len(self.cycles) + 1
        self.cycles.append(list(readings))
        self.fake_time.time += self.work
        if number in self.errors:
            raise self.errors[number]
        return self.results.get(number, True)

    def close(self) -> None:
        self.closed += 1
        if self.close_error is not None:
            raise self.close_error


def run(*arguments: str, writer: FakeWriter, fake_time: FakeTime) -> int:
    options = cli.parse_arguments(
        ["--parameters", PARAMETERS_FILE, "--seed", "1", *arguments], {}
    )
    return cli.run(
        options,
        writer=writer,
        clock=fake_time.clock,
        sleep=fake_time.sleep,
        now=lambda: FIXED_NOW,
    )


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def writer(fake_time: FakeTime) -> FakeWriter:
    return FakeWriter(fake_time)


def test_run_writes_every_cycle_and_closes_the_writer(
    writer: FakeWriter, fake_time: FakeTime
) -> None:
    assert run("--cycles", "5", writer=writer, fake_time=fake_time) == 0
    assert len(writer.cycles) == 5
    assert all(len(cycle) == SENSORS_PER_CYCLE for cycle in writer.cycles)
    assert writer.closed == 1


def test_run_sleeps_the_interval_minus_the_time_the_cycle_took(
    writer: FakeWriter, fake_time: FakeTime
) -> None:
    run("--cycles", "5", "--interval", "1.5", writer=writer, fake_time=fake_time)
    assert len(fake_time.sleeps) == 4
    assert fake_time.sleeps == pytest.approx([1.2] * 4)
    # The cycles start on a steady 1.5 s grid.
    assert fake_time.time == pytest.approx(4 * 1.5 + 0.3)


def test_run_never_sleeps_a_negative_time_when_a_cycle_is_slow(
    fake_time: FakeTime,
) -> None:
    slow = FakeWriter(fake_time, work=3.0)
    run("--cycles", "4", "--interval", "1.5", writer=slow, fake_time=fake_time)
    assert len(fake_time.sleeps) == 3
    assert all(seconds == 0 for seconds in fake_time.sleeps)


def test_run_with_one_cycle_does_not_sleep(writer: FakeWriter, fake_time: FakeTime) -> None:
    run("--cycles", "1", writer=writer, fake_time=fake_time)
    assert fake_time.sleeps == []
    assert writer.closed == 1


def test_failed_writes_do_not_stop_the_loop_and_are_counted_in_the_summary(
    writer: FakeWriter, fake_time: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    writer.results = {number: False for number in range(1, cli.SUMMARY_EVERY + 1)}
    with caplog.at_level(logging.INFO, logger="simulator.cli"):
        assert run("--cycles", str(cli.SUMMARY_EVERY), writer=writer, fake_time=fake_time) == 0
    assert len(writer.cycles) == cli.SUMMARY_EVERY
    summaries = [record.getMessage() for record in caplog.records if "cycles run" in record.getMessage()]
    assert summaries == [
        f"{cli.SUMMARY_EVERY} cycles run, {cli.SUMMARY_EVERY} failed writes since the last summary"
    ]


def test_summary_counts_only_failures_since_the_previous_one(
    writer: FakeWriter, fake_time: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    every = cli.SUMMARY_EVERY
    writer.results = {1: False, 2: False, every + 1: False}
    with caplog.at_level(logging.INFO, logger="simulator.cli"):
        run("--cycles", str(2 * every), writer=writer, fake_time=fake_time)
    summaries = [record.getMessage() for record in caplog.records if "cycles run" in record.getMessage()]
    assert summaries == [
        f"{every} cycles run, 2 failed writes since the last summary",
        f"{2 * every} cycles run, 1 failed writes since the last summary",
    ]


def test_an_exception_in_a_cycle_is_logged_once_and_the_loop_continues(
    writer: FakeWriter, fake_time: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    writer.errors = {2: RuntimeError("boom"), 3: RuntimeError("boom again")}
    with caplog.at_level(logging.INFO, logger="simulator.cli"):
        assert run("--cycles", "5", writer=writer, fake_time=fake_time) == 0
    assert len(writer.cycles) == 5
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "cycle 2 failed" in errors[0].getMessage()
    assert errors[0].exc_info is not None
    assert "cycle 4 ran without errors again" in caplog.text
    assert writer.closed == 1


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, SystemExit])
def test_an_interruption_during_sleep_stops_cleanly(
    interruption: type[BaseException], writer: FakeWriter, fake_time: FakeTime,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def interrupted_sleep(seconds: float) -> None:
        if len(writer.cycles) == 2:
            raise interruption
        fake_time.sleep(seconds)

    options = cli.parse_arguments(["--parameters", PARAMETERS_FILE, "--seed", "1"], {})
    with caplog.at_level(logging.INFO, logger="simulator.cli"):
        result = cli.run(
            options,
            writer=writer,
            clock=fake_time.clock,
            sleep=interrupted_sleep,
            now=lambda: FIXED_NOW,
        )
    assert result == 0
    assert len(writer.cycles) == 2
    assert writer.closed == 1
    assert "stopping" in caplog.text
    assert "stopped after 2 cycles" in caplog.text


def test_a_failure_while_closing_the_writer_is_logged_and_the_exit_code_is_zero(
    writer: FakeWriter, fake_time: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    writer.close_error = RuntimeError("close failed")
    with caplog.at_level(logging.ERROR, logger="simulator.cli"):
        assert run("--cycles", "2", writer=writer, fake_time=fake_time) == 0
    assert "closing the writer failed" in caplog.text


def test_run_with_a_missing_parameters_file_returns_one_and_never_writes(
    tmp_path: Path, writer: FakeWriter, fake_time: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    options = cli.parse_arguments(["--parameters", str(tmp_path / "missing.json")], {})
    with caplog.at_level(logging.ERROR, logger="simulator.cli"):
        assert cli.run(options, writer=writer, clock=fake_time.clock, sleep=fake_time.sleep) == 1
    assert writer.cycles == []
    assert "cannot load parameters" in caplog.text


def test_the_start_line_masks_the_password_in_the_uri(
    writer: FakeWriter, fake_time: FakeTime, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="simulator.cli"):
        run("--cycles", "1", "--uri", "mongodb://user:s3cret@db:27017/telemetry",
            writer=writer, fake_time=fake_time)
    start = [record.getMessage() for record in caplog.records
             if record.getMessage().startswith("starting")]
    assert len(start) == 1
    assert "user:***@db:27017" in start[0]
    assert "s3cret" not in caplog.text
