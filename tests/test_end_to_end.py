"""End-to-end: one Epic order through every Trust-side step built so far.

    order_message.txt
      -> store incoming message                  (database)
      -> pseudonymise + egress guard            (outbound JSON for AWS)
      -> register order                          (patient, sample, request)
      -- cloud side simulated: a result comes back carrying only the
         pseudonymised identifiers from the outbound JSON --
      -> re-identify from specimen + test        (single-hit lookup)
      -> record the ORU^R01 sent to the TIE and its ACK

The result composer does not exist yet, so the ORU^R01 text is a
placeholder built from the stored order segments.
"""

import json
import pathlib
from datetime import datetime, timezone

import pytest

from epic_cloud_bridge.database import open_database
from epic_cloud_bridge.database.analyses import set_analysis_run
from epic_cloud_bridge.database.incoming_messages import (
    get_incoming_message,
    record_incoming_message,
    set_incoming_message_outcome,
)
from epic_cloud_bridge.database.orders import register_order
from epic_cloud_bridge.database.outgoing_messages import (
    get_outgoing_message,
    record_delivery_attempt,
    record_outgoing_message,
)
from epic_cloud_bridge.database.reidentification import find_current_order
from epic_cloud_bridge.pseudonymiser import pseudonymise

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[1].joinpath("order_message.txt").read_text()
)
RECEIVED_TIME = datetime(2026, 10, 5, 10, 20, tzinfo=timezone.utc)
RUN_ID = "260126_A01303_0697_AHJF7LDRX7"

PATIENT_IDENTIFIERS = ("3124461", "NMD", "PENGUIN", "20260915")


@pytest.fixture
def connection(tmp_path):
    with open_database(tmp_path / "results.sqlite") as opened_connection:
        yield opened_connection


def receive_order(connection, raw_message):
    """What the listener will do with each inbound order."""
    incoming_message = record_incoming_message(
        connection, raw_message, received_at=RECEIVED_TIME.isoformat()
    )
    if incoming_message["status"] == "duplicate":
        set_incoming_message_outcome(
            connection, incoming_message["incoming_message_id"], "duplicate", "AA"
        )
        return incoming_message, None

    outbound_json, _ = pseudonymise(raw_message, now=RECEIVED_TIME)
    register_order(connection, incoming_message["incoming_message_id"])
    set_incoming_message_outcome(
        connection, incoming_message["incoming_message_id"], "processed", "AA"
    )
    return incoming_message, outbound_json


def test_order_round_trip_from_epic_to_cloud_and_back(connection):
    # 1-3. Order arrives, is stored, pseudonymised and registered
    incoming_message, outbound_json = receive_order(connection, ORDER_MESSAGE)

    stored_message = get_incoming_message(
        connection, incoming_message["incoming_message_id"]
    )
    assert stored_message["raw_message"] == ORDER_MESSAGE
    assert stored_message["status"] == "processed"
    assert stored_message["ack_code"] == "AA"

    # 4. Only the outbound JSON leaves the Trust: no patient identifiers
    outbound_payload = json.loads(outbound_json)
    for patient_identifier in PATIENT_IDENTIFIERS:
        assert patient_identifier not in outbound_json
    assert outbound_payload["specimen_id"] == "SP-26278R0001"
    assert outbound_payload["test_code"] == "R134.1"

    # 5. Cloud side (simulated): sample sequenced on a run, result released.
    #    The result carries only what was in the outbound JSON.
    result_from_cloud = {
        "specimen_id": outbound_payload["specimen_id"],
        "test_code": outbound_payload["test_code"],
        "run_id": RUN_ID,
        "result_summary": "Genetic diagnosis not identified",
    }
    order_before_run = find_current_order(
        connection,
        result_from_cloud["specimen_id"],
        result_from_cloud["test_code"],
    )
    set_analysis_run(connection, order_before_run["analysis_id"], RUN_ID)

    # 6. Re-identify from the pseudonymised identifiers alone
    reidentified_order = find_current_order(
        connection,
        result_from_cloud["specimen_id"],
        result_from_cloud["test_code"],
        run_id=result_from_cloud["run_id"],
    )
    assert reidentified_order["family_name"] == "NMD"
    assert reidentified_order["given_name"] == "PENGUIN"
    assert reidentified_order["date_of_birth"] == "2026-09-15"
    assert reidentified_order["filler_order_number"] == "100080162"
    assert reidentified_order["placer_order_number"] == "742725"
    assert reidentified_order["run_id"] == RUN_ID
    assert reidentified_order["created_from_message_id"] == (
        incoming_message["incoming_message_id"]
    )

    # 7. Result sent back to Epic and acknowledged
    placeholder_result_message = (
        "MSH|^~\\&|Genomics|218|Epic|Results|20261005103744||ORU^R01|45741|T|2.5.1\r"
        f"OBX|1|ST|5067^GLH RESULT SUMMARY||{result_from_cloud['result_summary']}"
    )
    outgoing_message_id = record_outgoing_message(
        connection,
        control_id="45741",
        message_type="ORU^R01",
        raw_message=placeholder_result_message,
        test_request_id=reidentified_order["test_request_id"],
        analysis_id=reidentified_order["analysis_id"],
        in_response_to_id=incoming_message["incoming_message_id"],
        result_status="F",
    )
    record_delivery_attempt(connection, outgoing_message_id, "sent", "AA")

    outgoing_message = get_outgoing_message(connection, outgoing_message_id)
    assert outgoing_message["status"] == "sent"
    assert outgoing_message["attempts"] == 1
    assert outgoing_message["analysis_id"] == reidentified_order["analysis_id"]


def test_resent_order_is_harmless(connection):
    receive_order(connection, ORDER_MESSAGE)
    resent_message, outbound_json = receive_order(connection, ORDER_MESSAGE)

    assert resent_message["status"] == "duplicate"
    assert outbound_json is None  # nothing sent to the cloud again
    for table_name in ("patient", "sample", "test_request", "analysis"):
        row_count = connection.execute(
            f"SELECT COUNT(*) FROM {table_name}"
        ).fetchone()[0]
        assert row_count == 1
    incoming_count = connection.execute(
        "SELECT COUNT(*) FROM incoming_message"
    ).fetchone()[0]
    assert incoming_count == 2
