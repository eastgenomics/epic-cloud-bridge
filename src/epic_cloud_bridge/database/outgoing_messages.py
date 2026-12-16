"""Recording messages sent to the TIE (results and order responses).

A message is stored before it is sent. Transport retries reuse the same
row and increase attempts. An amended report is a new row with
result_status 'C' and supersedes_id pointing at the original. Rows are
never deleted and what was sent never changes (triggers in schema.sql).
"""

import json
import logging
import sqlite3

from .connection import fetch_one

logger = logging.getLogger(__name__)


def record_outgoing_message(
    connection: sqlite3.Connection,
    control_id: str,
    message_type: str,
    raw_message: str,
    test_request_id: int | None = None,
    analysis_id: int | None = None,
    in_response_to_id: int | None = None,
    result_status: str | None = None,
    supersedes_id: int | None = None,
    message_json: dict | None = None,
) -> int:
    """Store a message before sending it; returns outgoing_message_id."""
    with connection:
        outgoing_message_id = connection.execute(
            """
            INSERT INTO outgoing_message (
                control_id, message_type, test_request_id, analysis_id,
                in_response_to_id, result_status, supersedes_id,
                raw_message, message_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                control_id,
                message_type,
                test_request_id,
                analysis_id,
                in_response_to_id,
                result_status,
                supersedes_id,
                raw_message,
                json.dumps(message_json) if message_json else None,
            ),
        ).lastrowid
    logger.info(
        "outgoing message %d recorded: type=%s control_id=%s analysis=%s",
        outgoing_message_id,
        message_type,
        control_id,
        analysis_id,
    )
    return outgoing_message_id


def record_delivery_attempt(
    connection: sqlite3.Connection,
    outgoing_message_id: int,
    status: str,
    ack_code: str | None = None,
) -> None:
    """Count a send attempt and store its outcome and the ACK."""
    with connection:
        connection.execute(
            """
            UPDATE outgoing_message
            SET attempts = attempts + 1, status = ?, ack_code = ?
            WHERE outgoing_message_id = ?
            """,
            (status, ack_code, outgoing_message_id),
        )
    logger.info(
        "outgoing message %d: delivery attempt status=%s ack=%s",
        outgoing_message_id,
        status,
        ack_code,
    )


def get_outgoing_message(
    connection: sqlite3.Connection, outgoing_message_id: int
) -> dict:
    outgoing_message = fetch_one(
        connection,
        "SELECT * FROM outgoing_message WHERE outgoing_message_id = ?",
        (outgoing_message_id,),
    )
    if outgoing_message is None:
        raise LookupError(f"no outgoing message {outgoing_message_id}")
    return outgoing_message


def find_result_messages_for_analysis(
    connection: sqlite3.Connection, analysis_id: int
) -> list[dict]:
    """ORU^R01 messages already recorded for an analysis, oldest first."""
    result_message_rows = connection.execute(
        """
        SELECT * FROM outgoing_message
        WHERE analysis_id = ? AND message_type = 'ORU^R01'
        ORDER BY outgoing_message_id
        """,
        (analysis_id,),
    ).fetchall()
    return [
        dict(result_message_row) for result_message_row in result_message_rows
    ]
