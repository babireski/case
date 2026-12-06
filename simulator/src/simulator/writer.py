"""MongoDB writer of the simulator.

The writer stores the readings of each cycle in one collection. It never stops
the simulator: when MongoDB fails, the error is logged, the cycle is dropped
and the writer reconnects later.

Reconnection uses a "next attempt" time instead of sleeping. After a failure
the writer refuses to touch the database until the time has come, so write
returns at once and the simulator loop keeps its pace. The wait starts at
INITIAL_DELAY seconds, doubles after every failed attempt and stops growing at
MAXIMUM_DELAY seconds (1, 2, 4, 8, 10, 10, ...). A successful write resets it.
An attempt against an unreachable server can still take as long as the server
selection timeout of the client (SERVER_SELECTION_TIMEOUT_MS).

The indexes are created on the first successful connection and again after
every reconnection. Creating an existing index is a no-op, so this is safe.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from urllib.parse import urlparse

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

from simulator.engine import Reading

logger = logging.getLogger(__name__)

DEFAULT_DATABASE = "telemetry"
DEFAULT_COLLECTION = "readings"

# Seconds to wait after the first failure and the longest wait between attempts.
INITIAL_DELAY = 1.0
MAXIMUM_DELAY = 10.0

# Time the client looks for a server before giving up, in milliseconds.
SERVER_SELECTION_TIMEOUT_MS = 2000


def _default_client_factory(uri: str) -> MongoClient:
    return MongoClient(uri, serverSelectionTimeoutMS=SERVER_SELECTION_TIMEOUT_MS)


def database_name(uri: str) -> str:
    """Return the database named in the path of the URI, or the default one."""
    path = urlparse(uri).path.strip("/")
    return path or DEFAULT_DATABASE


class Writer:
    """Write the readings of each cycle to MongoDB and survive its failures."""

    def __init__(
        self,
        uri: str,
        collection: str = DEFAULT_COLLECTION,
        client_factory: Callable[[str], MongoClient] = _default_client_factory,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Prepare the writer. No connection is made until the first write."""
        self._uri = uri
        self._database_name = database_name(uri)
        self._collection_name = collection
        self._client_factory = client_factory
        self._clock = clock
        self._client = None
        self._indexed = False
        self._down = False
        self._delay = INITIAL_DELAY
        self._next_attempt = 0.0

    @property
    def delay(self) -> float:
        """Seconds the next failure will wait before the following attempt."""
        return self._delay

    def write(self, readings: Iterable[Reading]) -> bool:
        """Store the readings of one cycle.

        Return True when they were stored. Return False when the cycle was
        dropped, either because MongoDB failed or because the wait before the
        next attempt is not over. PyMongoError never reaches the caller.
        """
        now = self._clock()
        if self._down and now < self._next_attempt:
            logger.debug("MongoDB is down, cycle dropped")
            return False
        documents = [reading.to_document() for reading in readings]
        try:
            if self._client is None:
                self._client = self._client_factory(self._uri)
            collection = self._client[self._database_name][self._collection_name]
            if not self._indexed:
                self._create_indexes(collection)
                self._indexed = True
            if documents:
                collection.insert_many(documents, ordered=True)
        except PyMongoError as error:
            self._fail(error, now)
            return False
        if self._down:
            logger.info("MongoDB connection restored")
        self._down = False
        self._delay = INITIAL_DELAY
        return True

    def close(self) -> None:
        """Close the connection. The writer reconnects on the next write."""
        if self._client is not None:
            self._client.close()
        self._client = None
        self._indexed = False

    @staticmethod
    def _create_indexes(collection) -> None:
        collection.create_index([("identifier", ASCENDING), ("timestamp", DESCENDING)])
        collection.create_index([("level", ASCENDING), ("timestamp", DESCENDING)])

    def _fail(self, error: PyMongoError, now: float) -> None:
        """Log the failure and schedule the next attempt."""
        wait = self._delay if self._down else INITIAL_DELAY
        self._delay = min(wait * 2, MAXIMUM_DELAY)
        self._next_attempt = now + wait
        self._down = True
        # The server may have restarted without its data, so check indexes again.
        self._indexed = False
        logger.error(
            "MongoDB write failed (%s: %s); cycle dropped, retrying in %.0f s",
            type(error).__name__, error, wait,
        )
