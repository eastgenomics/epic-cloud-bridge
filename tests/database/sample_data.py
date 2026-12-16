"""Shared sample order and helpers for the database tests."""

import pathlib
import sqlite3

from epic_cloud_bridge.database.incoming_messages import (
    record_incoming_message,
)
from epic_cloud_bridge.database.orders import register_order

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[2].joinpath("order_message.txt").read_text()
)
SPECIMEN_NUMBER = "SP-26278R0001"
UNKNOWN_SPECIMEN_NUMBER = "SP-00000R0000"
TEST_CODE = "R134.1"
RUN_ID = "260126_A01303_0697_AHJF7LDRX7"


def receive_and_register(
    connection: sqlite3.Connection, raw_message: str = ORDER_MESSAGE
) -> tuple[dict, dict]:
    """Store an order message and register it; returns both rows."""
    incoming_message = record_incoming_message(connection, raw_message)
    current_order = register_order(
        connection, incoming_message["incoming_message_id"]
    )
    return incoming_message, current_order


def count_rows(connection: sqlite3.Connection, table_name: str) -> int:
    return connection.execute(
        f"SELECT COUNT(*) FROM {table_name}"
    ).fetchone()[0]
