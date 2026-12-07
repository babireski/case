"""Example-based unit tests for the simulator status transitions."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from shared.sensors import Status
from shared.parameters import load, replace
from shared.transitions import ALLOWED, allowed
from simulator.transitions import INITIAL, transition

CONFIGURATION = Path(__file__).resolve().parents[2] / "config" / "parameters.json"
REPOSITORY = load(CONFIGURATION)


def custom_table(data):
    """Return the repository parameters with the transitions section replaced, as a table."""
    return replace(REPOSITORY, "transitions", data).transitions

ALLOWED_PAIRS = [
    (Status.RUNNING, Status.IDLE),
    (Status.IDLE, Status.RUNNING),
    (Status.RUNNING, Status.FAILURE),
    (Status.FAILURE, Status.MAINTENANCE),
    (Status.MAINTENANCE, Status.IDLE),
]

INVALID_PAIRS = [
    (Status.RUNNING, Status.MAINTENANCE),
    (Status.IDLE, Status.FAILURE),
    (Status.IDLE, Status.MAINTENANCE),
    (Status.FAILURE, Status.RUNNING),
    (Status.FAILURE, Status.IDLE),
    (Status.MAINTENANCE, Status.RUNNING),
    (Status.MAINTENANCE, Status.FAILURE),
]


def pair_id(pair):
    return f"{pair[0].value}->{pair[1].value}"


@pytest.fixture(scope="module")
def table():
    return REPOSITORY.transitions


def test_initial_status_is_running():
    """The simulator starts in the RUNNING status."""
    assert INITIAL is Status.RUNNING


@pytest.mark.parametrize("pair", ALLOWED_PAIRS, ids=pair_id)
def test_allowed_pairs_are_allowed(pair):
    """Each of the five permitted moves is reported as allowed."""
    assert allowed(*pair) is True


@pytest.mark.parametrize("pair", INVALID_PAIRS, ids=pair_id)
def test_invalid_pairs_are_not_allowed(pair):
    """Moves outside the permitted set are rejected."""
    assert allowed(*pair) is False


@pytest.mark.parametrize("status", list(Status), ids=lambda status: status.value)
def test_self_transition_is_not_allowed(status):
    """Staying in the same status is never an allowed move."""
    assert allowed(status, status) is False


def test_allowed_accepts_plain_strings():
    """Status names given as strings behave like Status members."""
    assert allowed("RUNNING", "FAILURE") is True
    assert allowed("RUNNING", "MAINTENANCE") is False
    assert allowed("IDLE", "IDLE") is False


@pytest.mark.parametrize("pair", ALLOWED_PAIRS, ids=pair_id)
def test_forced_allowed_target_is_returned(pair, table):
    """A forced target that is an allowed move becomes the next status."""
    current, target = pair
    assert transition(current, random.Random(0), table, forced=target) is target


@pytest.mark.parametrize("pair", INVALID_PAIRS, ids=pair_id)
def test_forced_disallowed_target_keeps_current(pair, table):
    """A forced target that is not an allowed move leaves the status unchanged."""
    current, target = pair
    assert transition(current, random.Random(0), table, forced=target) is current


@pytest.mark.parametrize("status", list(Status), ids=lambda status: status.value)
def test_forced_equal_to_current_keeps_current(status, table):
    """Forcing the current status keeps it."""
    assert transition(status, random.Random(0), table, forced=status) is status


def test_forced_strings_return_status():
    """String inputs are accepted and a Status member is returned."""
    result = transition("RUNNING", random.Random(0), {}, forced="IDLE")
    assert result is Status.IDLE
    assert isinstance(result, Status)
    assert transition("RUNNING", random.Random(0), {}, forced="MAINTENANCE") is Status.RUNNING


def test_repository_table_rows_sum_to_one_and_use_allowed_targets(table):
    """The shipped configuration loads into rows that sum to 1 with allowed targets only."""
    assert set(table) == set(Status)
    for status, row in table.items():
        assert sum(row.values()) == pytest.approx(1.0)
        assert set(row) <= {status, *ALLOWED[status]}


@pytest.mark.parametrize("seed", range(20))
def test_repository_table_steps_stay_within_allowed_moves(seed, table):
    """Every drawn step either stays or follows an allowed move."""
    generator = random.Random(seed)
    current = INITIAL
    for _ in range(50):
        following = transition(current, generator, table)
        assert isinstance(following, Status)
        assert following == current or allowed(current, following)
        current = following


@pytest.mark.parametrize("seed", range(5))
def test_custom_table_running_always_fails(seed):
    """A table that sends RUNNING to FAILURE with certainty always does so."""
    custom = custom_table(
        {
            "RUNNING": {"FAILURE": 1},
            "IDLE": {"IDLE": 1},
            "FAILURE": {"FAILURE": 1},
            "MAINTENANCE": {"MAINTENANCE": 1},
        }
    )
    assert transition(Status.RUNNING, random.Random(seed), custom) is Status.FAILURE


@pytest.mark.parametrize("status", list(Status), ids=lambda status: status.value)
def test_custom_table_always_stay_keeps_status(status):
    """A table where every status always stays returns the same status."""
    custom = custom_table({name.value: {name.value: 1} for name in Status})
    generator = random.Random(1)
    for _ in range(10):
        assert transition(status, generator, custom) is status


@pytest.mark.parametrize("seed", range(5))
def test_custom_table_idle_always_runs(seed):
    """A table that sends IDLE to RUNNING with certainty always does so."""
    custom = custom_table(
        {
            "RUNNING": {"RUNNING": 1},
            "IDLE": {"RUNNING": 1},
            "FAILURE": {"FAILURE": 1},
            "MAINTENANCE": {"MAINTENANCE": 1},
        }
    )
    assert transition(Status.IDLE, random.Random(seed), custom) is Status.RUNNING


def test_transition_requires_a_table():
    """Calling transition without a table raises TypeError."""
    with pytest.raises(TypeError):
        transition(Status.RUNNING, random.Random(0))
