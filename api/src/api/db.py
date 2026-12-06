"""MongoDB access of the API.

The client is created on first use and never connects by itself at import or
startup, so the API starts even when MongoDB is down. PyMongo reconnects on its
own and the client keeps no failed state: the first request after MongoDB comes
back succeeds without restarting the API.
"""

from __future__ import annotations

import threading
from urllib.parse import urlparse

from pymongo import MongoClient
from pymongo.database import Database

from api.config import get_settings

DEFAULT_DATABASE = "telemetry"
READINGS_COLLECTION = "readings"

# Milliseconds the client waits before giving up on a server or a connection.
SERVER_SELECTION_TIMEOUT_MS = 2000
CONNECT_TIMEOUT_MS = 2000
SOCKET_TIMEOUT_MS = 5000

_client: MongoClient | None = None
_lock = threading.Lock()


def database_name(uri: str) -> str:
    """Return the database named in the path of the URI, or the default one."""
    path = urlparse(uri).path.strip("/")
    return path or DEFAULT_DATABASE


def get_client() -> MongoClient:
    """Return the client of the process, creating it on first use (no connection is made)."""
    global _client
    with _lock:
        if _client is None:
            _client = MongoClient(
                get_settings().mongo_uri,
                serverSelectionTimeoutMS=SERVER_SELECTION_TIMEOUT_MS,
                connectTimeoutMS=CONNECT_TIMEOUT_MS,
                socketTimeoutMS=SOCKET_TIMEOUT_MS,
            )
        return _client


def close_client() -> None:
    """Close the client, if any. A later call to get_client creates a new one."""
    global _client
    with _lock:
        if _client is not None:
            _client.close()
        _client = None


def get_database() -> Database:
    """Return the telemetry database. Dependency for the endpoints."""
    return get_client()[database_name(get_settings().mongo_uri)]


class ReadingsRepository:
    """Access to the readings collection."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self.collection = database[READINGS_COLLECTION]

    def ping(self) -> None:
        """Check that the database answers. Raise PyMongoError when it does not."""
        self._database.command("ping")


def get_readings_repository() -> ReadingsRepository:
    """Return the readings repository. Dependency for the endpoints."""
    return ReadingsRepository(get_database())
