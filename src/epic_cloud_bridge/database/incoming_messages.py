"""Recording HL7 messages received from the TIE.

Every receipt is stored, including resends. Rows are never deleted and
their content never changes (enforced by triggers in schema.sql).
"""

import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timezone

from ..hl7.parser import parse
from .connection import fetch_one

logger = logging.getLogger(__name__)


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record_incoming_message(
    connection: sqlite3.Connection,
    raw_message: str,
    parsed_json: dict | None = None,
    parser_version: str | None = None,
    received_at: str | None = None,
) -> dict:
    """Store a received message; returns its row.

    A resend (same sending application and MSH-10, or identical content)
    gets status 'duplicate' and duplicate_of_id pointing at the first
    copy. Callers should not register orders from duplicates.
    """
    message = parse(raw_message)
    header_segment = message.single_segment("MSH")
    sending_application = message.get_value(header_segment, 3)
    control_id = message.get_value(header_segment, 10)
    message_hash = hashlib.sha256(raw_message.encode("utf-8")).hexdigest()
    received_at_text = received_at or utc_now_text()

    with connection:
        original_message = fetch_one(
            connection,
            """
            SELECT incoming_message_id FROM incoming_message
            WHERE duplicate_of_id IS NULL
              AND (
                  (sending_application = ? AND control_id = ?)
                  OR message_hash = ?
              )
            ORDER BY incoming_message_id
            LIMIT 1
            """,
            (sending_application, control_id, message_hash),
        )
        duplicate_of_id = (
            original_message["incoming_message_id"] if original_message else None
        )

        insert_cursor = connection.execute(
            """
            INSERT INTO incoming_message (
                received_at, raw_message, parsed_json, parser_version,
                parsed_at, message_hash, sending_application,
                sending_facility, message_type, control_id,
                duplicate_of_id, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                received_at_text,
                raw_message,
                json.dumps(parsed_json) if parsed_json else None,
                parser_version,
                received_at_text if parsed_json else None,
                message_hash,
                sending_application,
                message.get_value(header_segment, 4),
                message.get_value(header_segment, 9),
                control_id,
                duplicate_of_id,
                "duplicate" if duplicate_of_id else "received",
            ),
        )
    logger.info(
        "incoming message %d recorded: type=%s control_id=%s duplicate_of=%s",
        insert_cursor.lastrowid,
        message.get_value(header_segment, 9),
        control_id,
        duplicate_of_id,
    )
    return get_incoming_message(connection, insert_cursor.lastrowid)


def get_incoming_message(
    connection: sqlite3.Connection, incoming_message_id: int
) -> dict:
    incoming_message = fetch_one(
        connection,
        "SELECT * FROM incoming_message WHERE incoming_message_id = ?",
        (incoming_message_id,),
    )
    if incoming_message is None:
        raise LookupError(f"no incoming message {incoming_message_id}")
    return incoming_message


def set_incoming_message_outcome(
    connection: sqlite3.Connection,
    incoming_message_id: int,
    status: str,
    ack_code: str,
) -> None:
    """Record how a message was handled and the ACK sent back."""
    with connection:
        connection.execute(
            """
            UPDATE incoming_message SET status = ?, ack_code = ?
            WHERE incoming_message_id = ?
            """,
            (status, ack_code, incoming_message_id),
        )
    logger.info(
        "incoming message %d: status=%s ack=%s",
        incoming_message_id,
        status,
        ack_code,
    )
