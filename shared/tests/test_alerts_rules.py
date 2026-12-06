"""Example-based unit tests for the alert rules in shared.alerts."""

from __future__ import annotations

import pytest

from shared.alerts import Level, classify
from shared.sensors import Status


@pytest.mark.parametrize(
    ("identifier", "value", "expected"),
    [
        ("S01", 400.0, Level.NORMAL),
        ("S01", 850.0, Level.NORMAL),
        ("S01", 850.1, Level.WARNING),
        ("S02", 100.0, Level.NORMAL),
        ("S02", 200.0, Level.NORMAL),
        ("S02", 200.1, Level.CRITICAL),
        ("S04", "FAILURE", Level.WARNING),
        ("S04", Status.FAILURE, Level.WARNING),
        ("S04", "RUNNING", Level.NORMAL),
        ("S04", "IDLE", Level.NORMAL),
        ("S04", "MAINTENANCE", Level.NORMAL),
        ("S06", False, Level.CRITICAL),
        ("S06", True, Level.NORMAL),
        ("S09", 1800, Level.NORMAL),
        ("S09", 3200, Level.NORMAL),
        ("S09", 3201, Level.WARNING),
        ("S10", 50.0, Level.NORMAL),
        ("S10", 15.0, Level.NORMAL),
        ("S10", 14.9, Level.WARNING),
        ("S03", [0.9, 0.95, 1.0], Level.NORMAL),
        ("S05", 12345, Level.NORMAL),
        ("S07", 150.0, Level.NORMAL),
        ("S08", 90.0, Level.NORMAL),
    ],
    ids=lambda parameter: str(parameter),
)
def test_classify_returns_expected_level(identifier, value, expected):
    """Each rule returns the expected level, including at its boundary values."""
    assert classify(identifier, value) == expected


def test_classify_rejects_unknown_identifier():
    """An identifier outside the sensor catalog raises ValueError."""
    with pytest.raises(ValueError):
        classify("S99", 1.0)


def test_level_values_are_strings():
    """Level members carry the plain string values used in stored documents."""
    assert [level.value for level in Level] == ["NORMAL", "WARNING", "CRITICAL"]
    assert Level.CRITICAL == "CRITICAL"
