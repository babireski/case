"""Machine status transitions for the simulator (sensor S04).

The probability table comes from configuration, produced by
shared.parameters.load or shared.parameters.validate (the transitions field of
the result). Each step draws the
next status once from the row of the current status.
"""

from __future__ import annotations

import random

from shared.sensors import Status
from shared.transitions import Table, allowed

# Status the simulator starts in.
INITIAL = Status.RUNNING


def transition(
    current: Status | str,
    generator: random.Random,
    table: Table,
    forced: Status | str | None = None,
) -> Status:
    """Return the status for the next step.

    If forced is given, return it when the transition is allowed, otherwise
    keep current. Without forced, draw the next status once from the row of
    current in table using generator. The result may equal current.
    The table comes from configuration and must be produced by
    shared.parameters.validate or shared.parameters.load.
    """
    current = Status(current)
    if forced is not None:
        forced = Status(forced)
        return forced if allowed(current, forced) else current
    row = table[current]
    return generator.choices(list(row), weights=list(row.values()))[0]
