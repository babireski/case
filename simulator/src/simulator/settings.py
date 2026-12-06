"""Simulation parameters loaded from a JSON file that can change while running.

Settings reads the file once on creation and then, on every call to current,
checks whether the file changed. A saved valid file is applied from the next
call on; a saved invalid file is logged once and the last valid parameters stay
in use until the file is fixed.

A change is detected by the modification time (in nanoseconds) and the size of
the file. Bind mounts on Docker Desktop or WSL may report coarse modification
times, so a save that keeps the size and lands in the same timestamp tick can be
missed; the size reduces that risk but does not remove it. The starting values
(sensors.*.initial) are only used when the simulator starts, so changing them
takes effect on the next start.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path

from shared import parameters as parameters_module
from shared.parameters import Parameters

logger = logging.getLogger(__name__)

Signature = tuple[int, int]


class Settings:
    """Parameters read from a file, reloaded when the file changes."""

    def __init__(
        self,
        path: str | os.PathLike,
        *,
        loader: Callable[[str | os.PathLike], Parameters] = parameters_module.load,
        stat: Callable[[str | os.PathLike], os.stat_result] = os.stat,
    ) -> None:
        """Load the file now. Raises OSError or ValueError if it cannot be used."""
        self.path = Path(path)
        self._loader = loader
        self._stat = stat
        # The signature is read before the content, so a save in between is
        # noticed by the first call to current.
        signature = self._signature()
        self._parameters = loader(self.path)
        self._signature_loaded: Signature = signature
        self._signature_failed: Signature | None = None
        self._missing = False

    @property
    def parameters(self) -> Parameters:
        """The parameters in use, without checking the file."""
        return self._parameters

    def _signature(self) -> Signature:
        status = self._stat(self.path)
        return (status.st_mtime_ns, status.st_size)

    def current(self) -> Parameters:
        """Return the parameters in use, reloading them if the file changed.

        Never raises because of the file: when it is missing or invalid the last
        valid parameters are returned and the problem is logged once.
        """
        try:
            signature = self._signature()
        except OSError as error:
            # An editor may replace the file; keep going and look again next time.
            if not self._missing:
                logger.warning("cannot read %s, keeping the previous parameters: %s",
                               self.path, error)
                self._missing = True
            return self._parameters
        self._missing = False
        if signature in (self._signature_loaded, self._signature_failed):
            return self._parameters
        try:
            parameters = self._loader(self.path)
        except (OSError, ValueError) as error:
            self._signature_failed = signature
            logger.error("invalid parameters, keeping the previous ones: %s", error)
            return self._parameters
        self._parameters = parameters
        self._signature_loaded = signature
        self._signature_failed = None
        logger.info("parameters reloaded from %s", self.path)
        return self._parameters
