"""Shared sample order and helpers for the database tests."""

import pathlib
import sqlite3


ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[2].joinpath("order_message.txt").read_text()
)
SPECIMEN_NUMBER = "SP-26278R0001"
UNKNOWN_SPECIMEN_NUMBER = "SP-00000R0000"
TEST_CODE = "R134.1"
RUN_ID = "260126_A01303_0697_AHJF7LDRX7"


def count_rows(connection: sqlite3.Connection, table_name: str) -> int:
    return connection.execute(
        f"SELECT COUNT(*) FROM {table_name}"
    ).fetchone()[0]
