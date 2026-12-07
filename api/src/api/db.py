"""MongoDB access of the API.

The client is created on first use and never connects by itself at import or
startup, so the API starts even when MongoDB is down. PyMongo reconnects on its
own and the client keeps no failed state: the first request after MongoDB comes
back succeeds without restarting the API.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from pymongo import MongoClient
from pymongo.database import Database

from api.config import get_settings

DEFAULT_DATABASE = "telemetry"
READINGS_COLLECTION = "readings"
SETTINGS_COLLECTION = "settings"
PARAMETERS_ID = "parameters"
ALERT_LEVELS = ("WARNING", "CRITICAL")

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

    def find(
        self,
        sensor: str | None,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Return readings, newest first, optionally filtered by sensor and period.

        The bounds of the period are inclusive: start <= timestamp <= end.
        """
        query: dict[str, Any] = {}
        if sensor is not None:
            query["identifier"] = sensor
        period: dict[str, datetime] = {}
        if start is not None:
            period["$gte"] = start
        if end is not None:
            period["$lte"] = end
        if period:
            query["timestamp"] = period
        cursor = self.collection.find(query, {"_id": 0}).sort("timestamp", -1).limit(limit)
        return list(cursor)

    def alerts(
        self,
        level: str | None,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Return WARNING and CRITICAL readings, newest first.

        With a level, only that level is returned. The bounds of the period are
        inclusive: start <= timestamp <= end.
        """
        query: dict[str, Any] = {"level": {"$in": list(ALERT_LEVELS)} if level is None else level}
        period: dict[str, datetime] = {}
        if start is not None:
            period["$gte"] = start
        if end is not None:
            period["$lte"] = end
        if period:
            query["timestamp"] = period
        cursor = self.collection.find(query, {"_id": 0}).sort("timestamp", -1).limit(limit)
        return list(cursor)

    def aggregate(
        self,
        sensor: str,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Return the average of a numeric sensor per minute, oldest first.

        The bounds of the period are inclusive. When more than `limit` minutes
        match, the newest `limit` minutes are kept. Requires MongoDB 5.0 or later
        (`$dateTrunc`).
        """
        match: dict[str, Any] = {"identifier": sensor}
        period: dict[str, datetime] = {}
        if start is not None:
            period["$gte"] = start
        if end is not None:
            period["$lte"] = end
        if period:
            match["timestamp"] = period
        pipeline = [
            {"$match": match},
            {
                "$group": {
                    "_id": {"$dateTrunc": {"date": "$timestamp", "unit": "minute"}},
                    "average": {"$avg": "$value"},
                    "count": {"$sum": 1},
                }
            },
            {"$sort": {"_id": -1}},
            {"$limit": limit},
            {"$sort": {"_id": 1}},
            {"$project": {"_id": 0, "minute": "$_id", "average": 1, "count": 1}},
        ]
        return list(self.collection.aggregate(pipeline))

    def since(self, timestamp: datetime, limit: int) -> list[dict[str, Any]]:
        """Return readings with timestamp >= `timestamp`, oldest first, at most `limit`.

        The bound is inclusive on purpose: a cycle writes several readings with the same
        timestamp, so a reading of that cycle may be inserted after a first query. The
        caller drops the ones it already has.
        """
        cursor = (
            self.collection.find({"timestamp": {"$gte": timestamp}}, {"_id": 0})
            .sort([("timestamp", 1), ("identifier", 1)])
            .limit(limit)
        )
        return list(cursor)

    def latest(self) -> list[dict[str, Any]]:
        """Return the newest reading of each sensor, ordered by identifier."""
        pipeline = [
            {"$sort": {"identifier": 1, "timestamp": -1}},
            {"$group": {"_id": "$identifier", "document": {"$first": "$$ROOT"}}},
            {"$replaceRoot": {"newRoot": "$document"}},
            {"$project": {"_id": 0}},
            {"$sort": {"identifier": 1}},
        ]
        return list(self.collection.aggregate(pipeline))


def get_readings_repository() -> ReadingsRepository:
    """Return the readings repository. Dependency for the endpoints."""
    return ReadingsRepository(get_database())


class SettingsRepository:
    """Access to the settings collection, which holds the single parameters document."""

    def __init__(self, database: Database) -> None:
        self.collection = database[SETTINGS_COLLECTION]

    def find(self) -> dict[str, Any] | None:
        """Return the parameters document, or None when it does not exist."""
        return self.collection.find_one({"_id": PARAMETERS_ID})

    def seed(self, parameters: dict[str, Any], now: datetime) -> None:
        """Insert the document if it is missing. An existing document is never changed."""
        self.collection.update_one(
            {"_id": PARAMETERS_ID},
            {"$setOnInsert": {"parameters": parameters, "updated_at": now}},
            upsert=True,
        )

    def set_section(self, section: str, data: Any, now: datetime) -> None:
        """Replace one section of the stored document."""
        self.collection.update_one(
            {"_id": PARAMETERS_ID},
            {"$set": {f"parameters.{section}": data, "updated_at": now}},
        )


def get_settings_repository() -> SettingsRepository:
    """Return the settings repository. Dependency for the endpoints."""
    return SettingsRepository(get_database())
