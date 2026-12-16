import sqlite3
from contextlib import closing

import pytest

from epic_cloud_bridge.database import (
    SCHEMA_VERSION,
    SchemaVersionMismatch,
    open_database,
)
from epic_cloud_bridge.database.reidentification import find_current_order
from sample_data import SPECIMEN_NUMBER, TEST_CODE, receive_and_register

EXPECTED_TABLES = {
    "patient",
    "patient_identifier",
    "incoming_message",
    "sample",
    "test_request",
    "analysis",
    "outgoing_message",
}


def test_new_database_gets_every_table_and_the_schema_version(connection):
    table_names = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert EXPECTED_TABLES <= table_names
    schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert schema_version == SCHEMA_VERSION


def test_foreign_keys_are_enforced(connection):
    foreign_keys_enabled = connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]
    assert foreign_keys_enabled == 1


def test_data_survives_reopening_the_database(tmp_path):
    database_path = tmp_path / "results.sqlite"
    with open_database(database_path) as first_connection:
        receive_and_register(first_connection)
    with open_database(database_path) as second_connection:
        found_order = find_current_order(
            second_connection, SPECIMEN_NUMBER, TEST_CODE
        )
        assert found_order["family_name"] == "NMD"


def set_schema_version(database_path, schema_version):
    with closing(sqlite3.connect(database_path)) as raw_connection:
        raw_connection.execute(f"PRAGMA user_version = {schema_version}")


def read_schema_version(database_path):
    with closing(sqlite3.connect(database_path)) as raw_connection:
        return raw_connection.execute("PRAGMA user_version").fetchone()[0]


def test_database_from_another_schema_version_is_refused_and_left_untouched(
    tmp_path,
):
    database_path = tmp_path / "results.sqlite"
    with open_database(database_path):
        pass  # a real database built by the current schema
    newer_schema_version = SCHEMA_VERSION + 1
    set_schema_version(database_path, newer_schema_version)

    with pytest.raises(SchemaVersionMismatch):
        with open_database(database_path):
            pass

    assert read_schema_version(database_path) == newer_schema_version


def test_existing_database_without_schema_version_is_refused(tmp_path):
    database_path = tmp_path / "someone_elses.sqlite"
    with closing(sqlite3.connect(database_path)) as raw_connection:
        raw_connection.execute("CREATE TABLE patient (unrelated_column TEXT)")
        raw_connection.commit()

    with pytest.raises(SchemaVersionMismatch):
        with open_database(database_path):
            pass
