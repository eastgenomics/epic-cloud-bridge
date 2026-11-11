import sqlite3

import pytest

from epic_cloud_bridge.database.incoming_messages import (
    get_incoming_message,
    record_incoming_message,
    set_incoming_message_outcome,
)
from sample_data import ORDER_MESSAGE, count_rows


def test_incoming_message_stores_raw_text_and_header_fields(connection):
    incoming_message = record_incoming_message(connection, ORDER_MESSAGE)
    assert incoming_message["raw_message"] == ORDER_MESSAGE
    assert incoming_message["sending_application"] == "Epic"
    assert incoming_message["sending_facility"] == "CUH"
    assert incoming_message["message_type"] == "ORM^O01"
    assert incoming_message["control_id"] == "564480.319"
    assert incoming_message["status"] == "received"
    assert len(incoming_message["message_hash"]) == 64


def test_resent_message_is_stored_and_marked_duplicate(connection):
    first_copy = record_incoming_message(connection, ORDER_MESSAGE)
    second_copy = record_incoming_message(connection, ORDER_MESSAGE)
    assert count_rows(connection, "incoming_message") == 2
    assert second_copy["status"] == "duplicate"
    assert second_copy["duplicate_of_id"] == first_copy["incoming_message_id"]


def test_same_control_id_from_same_sender_is_a_duplicate(connection):
    first_copy = record_incoming_message(connection, ORDER_MESSAGE)
    resend_with_new_timestamp = ORDER_MESSAGE.replace(
        "20261005101931", "20261005111111"
    )
    second_copy = record_incoming_message(
        connection, resend_with_new_timestamp
    )
    assert second_copy["duplicate_of_id"] == first_copy["incoming_message_id"]


def test_incoming_message_outcome_and_ack_are_recorded(connection):
    incoming_message = record_incoming_message(connection, ORDER_MESSAGE)
    set_incoming_message_outcome(
        connection, incoming_message["incoming_message_id"], "processed", "AA"
    )
    updated_message = get_incoming_message(
        connection, incoming_message["incoming_message_id"]
    )
    assert updated_message["status"] == "processed"
    assert updated_message["ack_code"] == "AA"


def test_invalid_ack_code_is_rejected(connection):
    incoming_message = record_incoming_message(connection, ORDER_MESSAGE)
    with pytest.raises(sqlite3.IntegrityError):
        set_incoming_message_outcome(
            connection, incoming_message["incoming_message_id"], "processed", "OK"
        )


@pytest.mark.parametrize(
    "tampering_statement",
    [
        "DELETE FROM incoming_message",
        "UPDATE incoming_message SET raw_message = 'changed'",
        "UPDATE incoming_message SET control_id = 'changed'",
    ],
)
def test_incoming_messages_cannot_be_deleted_or_rewritten(
    connection, tampering_statement
):
    record_incoming_message(connection, ORDER_MESSAGE)
    with pytest.raises(sqlite3.IntegrityError):
        with connection:
            connection.execute(tampering_statement)
