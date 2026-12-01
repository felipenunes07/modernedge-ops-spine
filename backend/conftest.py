"""Tests that write to Postgres get a throwaway database, never the one the interface reads."""

import os
import uuid

import psycopg
import pytest


@pytest.fixture(scope="session")
def scratch_db_url():
    base = os.environ.get("DATABASE_URL", "")
    if not base:
        pytest.skip("needs DATABASE_URL")
    name = f"spine_test_{uuid.uuid4().hex[:8]}"
    server = base.rsplit("/", 1)[0]
    with psycopg.connect(f"{server}/postgres", autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    yield f"{server}/{name}"
    with psycopg.connect(f"{server}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
