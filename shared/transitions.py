"""Machine status transitions shared by the simulator and the API.

ALLOWED fixes which moves exist. The probability of each move, and of staying
in the same status, comes from configuration (the transitions section of
config/parameters.json) and is checked by shared.parameters. No probabilities
are defined in code.

Configuration rules:
- Each row sums to 1.
- Staying in a status is a self-transition. The average stay is
  1 / (1 - stay probability) steps. With the initial configuration this is
  about 50 steps for RUNNING, 5 for IDLE, 7 for FAILURE and 10 for
  MAINTENANCE, at 1-2 s per step.
- Only allowed targets (and the status itself) may appear in a row.
"""

from __future__ import annotations

from shared.sensors import Status

Table = dict[Status, dict[Status, float]]

# Business rule: which status can follow which. Not configurable.
ALLOWED: dict[Status, tuple[Status, ...]] = {
    Status.RUNNING: (Status.IDLE, Status.FAILURE),
    Status.IDLE: (Status.RUNNING,),
    Status.FAILURE: (Status.MAINTENANCE,),
    Status.MAINTENANCE: (Status.IDLE,),
}


def allowed(current: Status | str, target: Status | str) -> bool:
    """Return True if the machine may move from current to a different target."""
    current = Status(current)
    target = Status(target)
    return target != current and target in ALLOWED[current]
