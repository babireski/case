"""Shared fixtures of the API tests."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

CONNECTION_TIMEOUT_MS = 2000


@pytest.fixture
def mongo_database() -> Iterator[Database]:
    """Yield a throwaway database on the MongoDB named by MONGO_TEST_URI, dropped afterwards.

    The test is skipped when the variable is unset or the server does not answer
    within about two seconds. With REQUIRE_MONGO=1 it fails instead of skipping.
    """
    uri = os.environ.get("MONGO_TEST_URI")
    require = os.environ.get("REQUIRE_MONGO") == "1"

    def unavailable(reason: str) -> None:
        if require:
            pytest.fail(reason, pytrace=False)
        pytest.skip(reason)

    if not uri:
        unavailable("MONGO_TEST_URI is not set; a real MongoDB is required")
    client: MongoClient = MongoClient(
        uri,
        serverSelectionTimeoutMS=CONNECTION_TIMEOUT_MS,
        connectTimeoutMS=CONNECTION_TIMEOUT_MS,
    )
    try:
        client.admin.command("ping")
    except PyMongoError as error:
        client.close()
        unavailable(f"MongoDB at MONGO_TEST_URI is unreachable: {type(error).__name__}")
    name = f"test_{uuid.uuid4().hex}"
    try:
        yield client[name]
    finally:
        client.drop_database(name)
        client.close()
