"""End-to-end: one Epic order through every Trust-side step built so far.

    order_message.txt
      -> store incoming message                  (database)
      -> pseudonymise + egress guard            (outbound JSON for AWS)
      -> register order                          (patient, sample, request)
      -- cloud side simulated: a result comes back carrying only the
         pseudonymised identifiers from the outbound JSON --
      -> deanonymise: re-identify from specimen + test (single-hit
         lookup) and compose the ORU^R01 from the stored order
      -> record the send to the TIE and its ACK

MLLP sending is not built yet, so the send and ACK are simulated.
"""

import json
import pathlib
from datetime import datetime, timezone

import pytest

from epic_cloud_bridge.database import open_database
from epic_cloud_bridge.database.incoming_messages import (
    get_incoming_message,
    record_incoming_message,
    set_incoming_message_outcome,
)
from epic_cloud_bridge.database.orders import register_order
from epic_cloud_bridge.database.outgoing_messages import (
    get_outgoing_message,
    record_delivery_attempt,
)
from epic_cloud_bridge.database.reidentification import find_current_order
from epic_cloud_bridge.deanonymiser import deanonymise
from epic_cloud_bridge.hl7.parser import parse
from epic_cloud_bridge.pseudonymiser import pseudonymise

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[1].joinpath("order_message.txt").read_text()
)
RECEIVED_TIME = datetime(2026, 10, 5, 10, 20, tzinfo=timezone.utc)
RESULT_TIME = datetime(2026, 10, 5, 10, 37, 44, tzinfo=timezone.utc)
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
        "schema_version": 1,
        "specimen_id": outbound_payload["specimen_id"],
        "test_code": outbound_payload["test_code"],
        "run_id": RUN_ID,
        "result_status": "F",
        "result_summary": "Genetic diagnosis not identified",
        "result": "No pathogenic variants were detected.",
        "implications": "This result does not exclude a genetic diagnosis.",
        "test_methodology": "Targeted sequencing by NGS.",
    }
    for patient_identifier in PATIENT_IDENTIFIERS:
        assert patient_identifier not in json.dumps(result_from_cloud)

    # 6. Deanonymise: re-identify and compose the ORU^R01 for Epic
    outgoing_message = deanonymise(
        connection, json.dumps(result_from_cloud), composed_at=RESULT_TIME
    )
    reidentified_order = find_current_order(
        connection, "SP-26278R0001", "R134.1", run_id=RUN_ID
    )
    assert outgoing_message["analysis_id"] == reidentified_order["analysis_id"]
    assert outgoing_message["in_response_to_id"] == (
        incoming_message["incoming_message_id"]
    )

    result_message = parse(outgoing_message["raw_message"])
    patient_segment = result_message.single_segment("PID")
    common_order_segment = result_message.single_segment("ORC")
    observation_request_segment = result_message.single_segment("OBR")
    assert result_message.get_value(patient_segment, 3, 1) == "3124461"
    assert result_message.get_value(patient_segment, 5, 1) == "NMD"
    assert result_message.get_value(patient_segment, 5, 2) == "PENGUIN"
    assert result_message.get_value(patient_segment, 7) == "20260915"
    assert result_message.get_value(common_order_segment, 1) == "RE"
    assert result_message.get_value(common_order_segment, 2, 1) == "742725"
    assert (
        result_message.get_value(observation_request_segment, 3, 1)
        == "100080162"
    )
    first_observation = result_message.all_segments("OBX")[0]
    assert result_message.get_value(first_observation, 5) == (
        "Genetic diagnosis not identified"
    )

    # 7. Result sent to the TIE and acknowledged (MLLP simulated)
    record_delivery_attempt(
        connection, outgoing_message["outgoing_message_id"], "sent", "AA"
    )
    sent_message = get_outgoing_message(
        connection, outgoing_message["outgoing_message_id"]
    )
    assert sent_message["status"] == "sent"
    assert sent_message["attempts"] == 1
    assert sent_message["ack_code"] == "AA"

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
