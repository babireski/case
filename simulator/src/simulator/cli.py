"""Command line interface and main loop of the simulator.

Options and where their values come from (a flag always wins over the
environment variable, which wins over the default):

    --scenario NAME   SCENARIO       none (normal mode)
    --interval SEC    INTERVAL       1.5
    --uri URI         MONGO_URI      mongodb://localhost:27017/telemetry
    --parameters FILE PARAMETERS_FILE config/parameters.json
    --seed N          -              random
    --cycles N        -              run until stopped

--scenario may be repeated and also accepts a comma separated list, like the
SCENARIO variable: "--scenario overheat --scenario unsafe" and
"--scenario overheat,unsafe" are the same. An unknown scenario name or an
interval outside 1.0 to 2.0 seconds is a usage error: a message on stderr and
exit code 2. A parameters file that is missing or invalid is a configuration
error: it is logged and the exit code is 1. A normal stop (--cycles reached,
Ctrl+C or SIGTERM) exits with 0.

The main loop never stops because of an error inside a cycle. Database failures
are handled by the writer; any other exception is logged and the next cycle
runs as usual.
"""

from __future__ import annotations

import argparse
import logging
import os
import random
import signal
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from simulator.engine import Scenario, State, step
from simulator.settings import Settings
from simulator.writer import Writer

logger = logging.getLogger(__name__)

DEFAULT_URI = "mongodb://localhost:27017/telemetry"
DEFAULT_PARAMETERS_FILE = "config/parameters.json"
DEFAULT_INTERVAL = 1.5
MINIMUM_INTERVAL = 1.0
MAXIMUM_INTERVAL = 2.0

# A summary line is logged every this many cycles.
SUMMARY_EVERY = 20

EXIT_OK = 0
EXIT_CONFIGURATION = 1
EXIT_USAGE = 2


def _interval(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number: {text!r}") from None
    if not MINIMUM_INTERVAL <= value <= MAXIMUM_INTERVAL:
        raise argparse.ArgumentTypeError(
            f"must be between {MINIMUM_INTERVAL} and {MAXIMUM_INTERVAL} seconds, got {text}"
        )
    return value


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {text}")
    return value


def _names(values: Sequence[str]) -> list[str]:
    """Split comma separated values and drop empty items."""
    return [name.strip() for value in values for name in value.split(",") if name.strip()]


def parse_arguments(
    arguments: Sequence[str] | None = None,
    environment: Mapping[str, str] | None = None,
) -> argparse.Namespace:
    """Parse the command line. Exits with code 2 on a usage error.

    The result has scenarios (a sorted list of Scenario), interval, uri,
    parameters, seed and cycles.
    """
    environment = os.environ if environment is None else environment
    valid = ", ".join(scenario.value for scenario in Scenario)
    parser = argparse.ArgumentParser(
        prog="simulator",
        description="Generate factory telemetry and store it in MongoDB.",
    )
    parser.add_argument(
        "--scenario", action="append", metavar="NAME", default=None,
        help=f"alert scenario, repeatable or comma separated ({valid}); "
             "default: SCENARIO variable, else normal mode",
    )
    parser.add_argument(
        "--interval", type=_interval, default=environment.get("INTERVAL") or str(DEFAULT_INTERVAL),
        help=f"seconds between cycles, {MINIMUM_INTERVAL} to {MAXIMUM_INTERVAL} "
             f"(INTERVAL variable, default {DEFAULT_INTERVAL})",
    )
    parser.add_argument(
        "--uri", default=environment.get("MONGO_URI") or DEFAULT_URI,
        help=f"MongoDB connection string (MONGO_URI variable, default {DEFAULT_URI})",
    )
    parser.add_argument(
        "--parameters", default=environment.get("PARAMETERS_FILE") or DEFAULT_PARAMETERS_FILE,
        help="JSON file with the parameters "
             f"(PARAMETERS_FILE variable, default {DEFAULT_PARAMETERS_FILE})",
    )
    parser.add_argument("--seed", type=int, default=None, help="seed for a reproducible run")
    parser.add_argument(
        "--cycles", type=_positive, default=None, help="stop after this many cycles",
    )
    options = parser.parse_args(arguments)

    if options.scenario is None:
        names = _names([environment.get("SCENARIO", "")])
        source = "SCENARIO variable"
    else:
        names = _names(options.scenario)
        source = "--scenario"
    unknown = [name for name in names if name not in {scenario.value for scenario in Scenario}]
    if unknown:
        parser.error(f"unknown scenario in {source}: {', '.join(unknown)} (valid: {valid})")
    options.scenarios = sorted({Scenario(name) for name in names}, key=lambda s: s.value)
    del options.scenario
    return options


def mask_uri(uri: str) -> str:
    """Return the URI with the password replaced by ***."""
    try:
        parts = urlsplit(uri)
        if parts.password is None:
            return uri
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        if parts.port:
            host = f"{host}:{parts.port}"
        user = parts.username or ""
        return urlunsplit(parts._replace(netloc=f"{user}:***@{host}"))
    except ValueError:
        return "<unparseable URI>"


def run(
    options: argparse.Namespace,
    *,
    writer: Writer | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> int:
    """Run the simulator and return the exit code.

    A cycle starts every options.interval seconds, measured with clock; the time
    a cycle takes is subtracted from the wait. The parameters file is checked at
    the start of every cycle; once seeded, the parameters document in MongoDB is
    read every 5 seconds instead (see simulator.settings). No exception from a cycle leaves
    this function. It returns after options.cycles cycles, or when it is
    interrupted (KeyboardInterrupt or SystemExit).
    """
    try:
        settings = Settings(options.parameters, uri=options.uri)
    except (OSError, ValueError) as error:
        logger.error("cannot load parameters: %s", error)
        return EXIT_CONFIGURATION

    seed = options.seed if options.seed is not None else random.SystemRandom().randrange(2**32)
    generator = random.Random(seed)
    # The starting values are only read here; the other parameters are read
    # again every cycle, so a saved parameters file applies without a restart.
    state = State.initial(settings.parameters)
    if writer is None:
        writer = Writer(options.uri)
    logger.info(
        "starting: uri=%s interval=%.2fs scenarios=%s parameters=%s seed=%d",
        mask_uri(options.uri), options.interval,
        ",".join(scenario.value for scenario in options.scenarios) or "none",
        options.parameters, seed,
    )

    cycle = 0
    failed_writes = 0
    failing = False
    next_start = clock()
    try:
        while options.cycles is None or cycle < options.cycles:
            cycle += 1
            try:
                readings = step(state, generator, settings.current(), now(), options.scenarios)
                if not writer.write(readings):
                    failed_writes += 1
                if failing:
                    logger.info("cycle %d ran without errors again", cycle)
                    failing = False
            except Exception:
                failed_writes += 1
                if not failing:
                    logger.exception("cycle %d failed; continuing", cycle)
                    failing = True
            if cycle % SUMMARY_EVERY == 0:
                logger.info("%d cycles run, %d failed writes since the last summary",
                            cycle, failed_writes)
                failed_writes = 0
            if options.cycles is not None and cycle >= options.cycles:
                break
            next_start += options.interval
            current = clock()
            if next_start < current:
                next_start = current  # Fell behind: do not rush to catch up.
            sleep(next_start - current)
    except (KeyboardInterrupt, SystemExit):
        logger.info("stopping")
    finally:
        try:
            writer.close()
        except Exception:
            logger.exception("closing the writer failed")
        settings.close()
    logger.info("stopped after %d cycles", cycle)
    return EXIT_OK


def _stop_on_terminate(signal_number, frame) -> None:
    raise KeyboardInterrupt


def main(arguments: Sequence[str] | None = None) -> int:
    """Entry point. Return the process exit code."""
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=level if level in logging.getLevelNamesMapping() else "INFO",
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    options = parse_arguments(arguments)
    signal.signal(signal.SIGTERM, _stop_on_terminate)
    return run(options)


if __name__ == "__main__":
    raise SystemExit(main())
