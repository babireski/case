"""Machine status transitions shared by the simulator and the API.

ALLOWED fixes which moves exist. The probability of each move, and of staying
in the same status, comes from configuration (config/transitions.json) and is
checked by validate. No probabilities are defined in code.

Configuration rules:
- Each row sums to 1.
- Staying in a status is a self-transition. The average stay is
  1 / (1 - stay probability) steps. With the initial configuration this is
  about 50 steps for RUNNING, 5 for IDLE, 7 for FAILURE and 10 for
  MAINTENANCE, at 1-2 s per step.
- Only allowed targets (and the status itself) may appear in a row.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping

from shared.sensors import Status

Table = dict[Status, dict[Status, float]]

# Business rule: which status can follow which. Not configurable.
ALLOWED: dict[Status, tuple[Status, ...]] = {
    Status.RUNNING: (Status.IDLE, Status.FAILURE),
    Status.IDLE: (Status.RUNNING,),
    Status.FAILURE: (Status.MAINTENANCE,),
    Status.MAINTENANCE: (Status.IDLE,),
}

# Tolerance for the sum of a row.
_TOLERANCE = 1e-6


def allowed(current: Status | str, target: Status | str) -> bool:
    """Return True if the machine may move from current to a different target."""
    current = Status(current)
    target = Status(target)
    return target != current and target in ALLOWED[current]


def _status(name: object, description: str) -> Status:
    try:
        return Status(name)
    except ValueError:
        raise ValueError(f"{description} {name!r} is not a known status") from None


def validate(data: Mapping[str, Mapping[str, float]]) -> Table:
    """Check transition probabilities and return them as a Table.

    The input has the JSON shape: status names as keys. It is not modified.
    Rules:
    - All four statuses must have a row.
    - A row may only contain the status itself and the statuses in ALLOWED.
      Any other key is rejected, even with value 0.
    - Targets missing from a row get probability 0.0.
    - Each value is a real number (not a bool) in [0, 1].
    - Each row sums to 1 within 1e-6.

    Raises ValueError with a message naming the row and the reason.
    """
    if not isinstance(data, Mapping):
        raise ValueError("Transition table must be a mapping of status to row")
    rows: dict[Status, Mapping[str, float]] = {}
    for key, row in data.items():
        status = _status(key, "Row")
        if not isinstance(row, Mapping):
            raise ValueError(f"Row {status.value} must be a mapping of status to probability")
        rows[status] = row
    missing = [status.value for status in Status if status not in rows]
    if missing:
        raise ValueError(f"Missing rows: {', '.join(missing)}")

    table: Table = {}
    for status in Status:
        permitted = (status, *ALLOWED[status])
        result: dict[Status, float] = {target: 0.0 for target in permitted}
        for key, value in rows[status].items():
            target = _status(key, f"Row {status.value}: target")
            if target not in permitted:
                raise ValueError(
                    f"Row {status.value}: transition to {target.value} is not allowed"
                )
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(
                    f"Row {status.value}: value for {target.value} must be a number, got {value!r}"
                )
            if not math.isfinite(value):
                raise ValueError(
                    f"Row {status.value}: value for {target.value} must be finite, got {value!r}"
                )
            if not 0.0 <= value <= 1.0:
                raise ValueError(
                    f"Row {status.value}: value for {target.value} must be between 0 and 1, "
                    f"got {value!r}"
                )
            result[target] = float(value)
        total = sum(result.values())
        if abs(total - 1.0) > _TOLERANCE:
            raise ValueError(f"Row {status.value}: probabilities must sum to 1, got {total}")
        table[status] = result
    return table


def serialize(table: Table) -> dict[str, dict[str, float]]:
    """Return the table with plain string keys, ready for JSON."""
    return {
        status.value: {target.value: probability for target, probability in row.items()}
        for status, row in table.items()
    }


def load(path: str | os.PathLike) -> Table:
    """Read a JSON file with transition probabilities and return a validated Table.

    Raises FileNotFoundError if the file does not exist, and ValueError
    (mentioning the path) if the JSON is invalid or the table fails validate.
    """
    with open(path, encoding="utf-8") as file:
        text = file.read()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: invalid JSON: {error}") from error
    try:
        return validate(data)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
