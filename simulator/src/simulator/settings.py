"""Simulation parameters, kept in MongoDB and seeded from a JSON file.

At first the parameters come from the file, which is reloaded when it changes.
When Settings can reach MongoDB it copies the content of the file into the
document `parameters` of the collection `settings` with `$setOnInsert` (an
existing document is never overwritten), reads the document back and, from then
on, ignores the file. The document is read again every POLL_INTERVAL seconds, so
a change made through the API applies without restarting the simulator. The
document has the shape {_id: "parameters", parameters: {...}, updated_at}, the
same one the API uses.

If MongoDB is down or the document is invalid, the error is logged once and the
last valid parameters stay in use. Until a document has been read successfully,
the file stays the source. Database access is retried at most once per
POLL_INTERVAL, so a failure delays a cycle by at most the client timeout.

A file change is detected by the modification time (in nanoseconds) and the size
of the file. Bind mounts on Docker Desktop or WSL may report coarse modification
times, so a save that keeps the size and lands in the same timestamp tick can be
missed; the size reduces that risk but does not remove it. The starting values
(sensors.*.initial) are only used when the simulator starts, so changing them
takes effect on the next start.
"""
from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from shared import parameters as parameters_module
from shared.parameters import Parameters
from simulator.writer import SERVER_SELECTION_TIMEOUT_MS, database_name

logger = logging.getLogger(__name__)

Signature = tuple[int, int]

SETTINGS_COLLECTION = "settings"
PARAMETERS_ID = "parameters"

# Seconds between two reads of the document in MongoDB.
POLL_INTERVAL = 5.0


def _default_client_factory(uri: str) -> MongoClient:
    return MongoClient(uri, serverSelectionTimeoutMS=SERVER_SELECTION_TIMEOUT_MS)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Settings:
    """Parameters from MongoDB (seeded from a file), or from the file until then."""

    def __init__(
        self,
        path: str | os.PathLike,
        *,
        uri: str | None = None,
        loader: Callable[[str | os.PathLike], Parameters] = parameters_module.load,
        stat: Callable[[str | os.PathLike], os.stat_result] = os.stat,
        client_factory: Callable[[str], MongoClient] = _default_client_factory,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _utc_now,
        poll_interval: float = POLL_INTERVAL,
    ) -> None:
        """Load the file now and, with a uri, try the database once.

        Raises OSError or ValueError if the file cannot be used. Without a uri
        MongoDB is not used and the file stays the only source.
        """
        self.path = Path(path)
        self._loader = loader
        self._stat = stat
        self._uri = uri
        self._client_factory = client_factory
        self._clock = clock
        self._now = now
        self._poll_interval = poll_interval
        self._client: MongoClient | None = None
        self._from_database = False
        self._next_poll = 0.0
        self._database_error: str | None = None
        # The signature is read before the content, so a save in between is
        # noticed by the first call to current.
        signature = self._signature()
        self._parameters = loader(self.path)
        self._signature_loaded: Signature = signature
        self._signature_failed: Signature | None = None
        self._missing = False
        self._poll_database()

    @property
    def parameters(self) -> Parameters:
        """The parameters in use, without checking the file."""
        return self._parameters

    def _signature(self) -> Signature:
        status = self._stat(self.path)
        return (status.st_mtime_ns, status.st_size)

    def close(self) -> None:
        """Close the MongoDB client, if any."""
        if self._client is not None:
            try:
                self._client.close()
            except PyMongoError:
                logger.debug("closing the settings client failed", exc_info=True)
        self._client = None

    def current(self) -> Parameters:
        """Return the parameters in use.

        Once the document in MongoDB has been read, it is read again every
        poll interval and the file is ignored. Before that, the file is reloaded
        when it changes. Never raises because of the file or the database: the
        last valid parameters are returned and the problem is logged once.
        """
        if self._from_database:
            self._poll_database()
            return self._parameters
        parameters = self._current_from_file()
        self._poll_database()
        return self._parameters if self._from_database else parameters

    def _poll_database(self) -> None:
        """Seed and read the document if the poll interval has passed."""
        if self._uri is None:
            return
        now = self._clock()
        if now < self._next_poll:
            return
        self._next_poll = now + self._poll_interval
        try:
            if self._client is None:
                self._client = self._client_factory(self._uri)
            collection = self._client[database_name(self._uri)][SETTINGS_COLLECTION]
            if not self._from_database:
                self._seed(collection)
            document = collection.find_one({"_id": PARAMETERS_ID})
            if document is None:
                # Deleted after we started: put the last valid parameters back.
                self._seed(collection)
                document = collection.find_one({"_id": PARAMETERS_ID})
        except PyMongoError as error:
            self._report_database_error(f"MongoDB unavailable ({type(error).__name__}: {error})")
            return
        try:
            parameters = parameters_module.validate(document["parameters"])
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            self._report_database_error(f"invalid parameters document: {error}")
            return
        if self._database_error is not None:
            logger.info("settings document is readable again")
            self._database_error = None
        if not self._from_database:
            logger.info("parameters now come from MongoDB; the file is ignored")
        elif parameters != self._parameters:
            logger.info("parameters reloaded from MongoDB")
        if parameters != self._parameters:
            self._parameters = parameters
        self._from_database = True

    def _seed(self, collection: Any) -> None:
        """Insert the parameters in use if the document is missing; never overwrite."""
        collection.update_one(
            {"_id": PARAMETERS_ID},
            {"$setOnInsert": {
                "parameters": parameters_module.serialize(self._parameters),
                "updated_at": self._now(),
            }},
            upsert=True,
        )

    def _report_database_error(self, message: str) -> None:
        """Log a database problem once until it changes or goes away."""
        if message != self._database_error:
            logger.error("%s; keeping the previous parameters", message)
            self._database_error = message

    def _current_from_file(self) -> Parameters:
        """Return the parameters in use, reloading them if the file changed.

        When the file is missing or invalid the last valid parameters are
        returned and the problem is logged once.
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
