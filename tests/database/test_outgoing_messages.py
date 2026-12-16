import sqlite3

import pytest

from epic_cloud_bridge.database.outgoing_messages import (
    find_result_messages_for_analysis,
    get_outgoing_message,
    record_delivery_attempt,
    record_outgoing_message,
)
from sample_data import receive_and_register


def test_outgoing_result_and_delivery_attempts_are_recorded(connection):
    incoming_message, current_order = receive_and_register(connection)
    outgoing_message_id = record_outgoing_message(
        connection,
        control_id="45741",
        message_type="ORU^R01",
        raw_message="MSH|^~\\&|Genomics|...",
        test_request_id=current_order["test_request_id"],
        analysis_id=current_order["analysis_id"],
        in_response_to_id=incoming_message["incoming_message_id"],
        result_status="F",
    )
    record_delivery_attempt(connection, outgoing_message_id, "failed")
    record_delivery_attempt(
        connection, outgoing_message_id, "sent", ack_code="AA"
    )

    outgoing_message = get_outgoing_message(connection, outgoing_message_id)
    assert outgoing_message["attempts"] == 2
    assert outgoing_message["status"] == "sent"
    assert outgoing_message["ack_code"] == "AA"


def test_amended_report_supersedes_the_original(connection):
    _, current_order = receive_and_register(connection)
    original_report_id = record_outgoing_message(
        connection,
        control_id="45741",
        message_type="ORU^R01",
        raw_message="original",
        test_request_id=current_order["test_request_id"],
        result_status="F",
    )
    amended_report_id = record_outgoing_message(
        connection,
        control_id="45742",
        message_type="ORU^R01",
        raw_message="amended",
        test_request_id=current_order["test_request_id"],
        result_status="C",
        supersedes_id=original_report_id,
    )
    amended_report = get_outgoing_message(connection, amended_report_id)
    assert amended_report["supersedes_id"] == original_report_id


@pytest.mark.parametrize(
    "tampering_statement",
    [
        "DELETE FROM outgoing_message",
        "UPDATE outgoing_message SET raw_message = 'changed'",
    ],
)
def test_sent_message_content_cannot_be_changed(
    connection, tampering_statement
):
    record_outgoing_message(
        connection, control_id="45741", message_type="ORU^R01",
        raw_message="original",
    )
    with pytest.raises(sqlite3.IntegrityError):
        with connection:
            connection.execute(tampering_statement)


def test_duplicate_outgoing_control_id_is_rejected(connection):
    record_outgoing_message(
        connection, control_id="45741", message_type="ORU^R01",
        raw_message="first",
    )
    with pytest.raises(sqlite3.IntegrityError):
        record_outgoing_message(
            connection, control_id="45741", message_type="ORU^R01",
            raw_message="second",
        )


def test_result_messages_are_found_by_analysis(connection):
    _, current_order = receive_and_register(connection)
    analysis_id = current_order["analysis_id"]
    assert find_result_messages_for_analysis(connection, analysis_id) == []

    for control_id, message_type in (
        ("first-result", "ORU^R01"),
        ("an-ack", "ACK"),
        ("second-result", "ORU^R01"),
    ):
        record_outgoing_message(
            connection,
            control_id=control_id,
            message_type=message_type,
            raw_message="MSH|...",
            analysis_id=analysis_id,
        )

    result_messages = find_result_messages_for_analysis(connection, analysis_id)
    assert [
        result_message["control_id"] for result_message in result_messages
    ] == ["first-result", "second-result"]
