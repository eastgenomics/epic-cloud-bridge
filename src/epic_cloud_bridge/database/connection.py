"""Opening the results database and creating or checking its schema.

The database is SQLite: one file, Python standard library, no server.
It holds patient identifiers and must stay on Trust storage.

    from epic_cloud_bridge.database import open_database

    with open_database("results.sqlite") as connection:
        ...
"""

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .errors import SchemaVersionMismatch

# Bump when schema.sql changes; opening a database with a different
# version fails instead of silently using the wrong layout.
SCHEMA_VERSION = 1

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


@contextmanager
def open_database(database_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open (creating if new) the database and always close it after.

    Rows come back as sqlite3.Row, so columns can be read by name.
    """
    connection = sqlite3.connect(database_path)
    try:
        connection.row_factory = sqlite3.Row
        # SQLite only enforces REFERENCES when this is switched on
        connection.execute("PRAGMA foreign_keys = ON")
        create_or_check_schema(connection)
        yield connection
    finally:
        connection.close()


def create_or_check_schema(connection: sqlite3.Connection) -> None:
    """Create the tables in a new database, or check an existing one."""
    current_version = connection.execute("PRAGMA user_version").fetchone()[0]

    if current_version == 0:
        existing_object_count = connection.execute(
            "SELECT COUNT(*) FROM sqlite_master"
        ).fetchone()[0]
        if existing_object_count:
            raise SchemaVersionMismatch(
                "database already has tables but no schema version; "
                "it was not created by this code"
            )
        logger.info("creating schema version %d", SCHEMA_VERSION)
        schema_sql = SCHEMA_PATH.read_text()
        # one transaction: either the whole schema and its version are
        # written, or nothing is
        connection.executescript(
            "BEGIN;\n"
            f"{schema_sql}\n"
            f"PRAGMA user_version = {SCHEMA_VERSION};\n"
            "COMMIT;"
        )
    elif current_version != SCHEMA_VERSION:
        raise SchemaVersionMismatch(
            f"database is schema version {current_version}, "
            f"code expects {SCHEMA_VERSION}"
        )


def fetch_one(
    connection: sqlite3.Connection, query: str, parameters: tuple
) -> dict | None:
    """First matching row as a dict, or None."""
    row = connection.execute(query, parameters).fetchone()
    return dict(row) if row else None
