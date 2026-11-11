import json
import pathlib
from datetime import datetime, timezone

import pytest

from epic_cloud_bridge.pseudonymise import (
    EgressRejected,
    UnsupportedMessage,
    egress_guard,
    pseudonymise,
)

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[1].joinpath("order_message.txt").read_text()
)
FIXED_TIME = datetime(2026, 10, 5, 10, 20, tzinfo=timezone.utc)


def test_outbound_json_is_allowlisted_and_free_of_identifiers():
    outbound_json, _ = pseudonymise(ORDER_MESSAGE, now=FIXED_TIME)
    assert json.loads(outbound_json) == {
        "schema_version": 1,
        "specimen_id": "SP-26278R0001",
        "test_code": "LAB9620",
        "clinical_indication": "R134.1",
        "received_at": "2026-10-05T10:20:00+00:00",
    }
    identifiers_that_must_not_leave = (
        "3124461",  # MRN
        "PENGUIN",  # surname
        "20260915",  # date of birth
        "100080162",  # Beaker filler order ID
        "742725",  # Epic placer order ID
    )
    for identifier in identifiers_that_must_not_leave:
        assert identifier not in outbound_json


def test_order_index_entry_keeps_identifiers_for_result_composer():
    _, order_index_entry = pseudonymise(ORDER_MESSAGE, now=FIXED_TIME)
    assert order_index_entry["mrn"] == "3124461"
    assert order_index_entry["filler_order_id"] == "100080162"
    assert order_index_entry["pid_segment"].startswith("PID|1||3124461")
    assert order_index_entry["orc_segment"].startswith(
        "ORC|NW|742725^EPC||SP-26278R0001"
    )


def test_accepts_carriage_return_or_line_feed_segment_endings():
    message_with_carriage_returns = ORDER_MESSAGE.replace("\n", "\r")
    assert (
        pseudonymise(message_with_carriage_returns, now=FIXED_TIME)[0]
        == pseudonymise(ORDER_MESSAGE, now=FIXED_TIME)[0]
    )


@pytest.mark.parametrize(
    "original_text, replacement_text",
    [
        ("ORM^O01", "ADT^A01"),  # wrong message type
        ("ORC|NW|", "ORC|CA|"),  # cancellation not in v1
    ],
)
def test_unsupported_messages_are_rejected(original_text, replacement_text):
    unsupported_message = ORDER_MESSAGE.replace(original_text, replacement_text)
    with pytest.raises(UnsupportedMessage):
        pseudonymise(unsupported_message, now=FIXED_TIME)


def test_invalid_specimen_id_is_rejected():
    message_with_bad_specimen_id = ORDER_MESSAGE.replace(
        "SP-26278R0001", "PENGUIN"
    )
    with pytest.raises(EgressRejected):
        pseudonymise(message_with_bad_specimen_id, now=FIXED_TIME)


def test_guard_rejects_keys_not_on_allowlist():
    with pytest.raises(EgressRejected):
        egress_guard({"schema_version": 1, "surname": "x"}, [])


def test_guard_catches_identifier_hidden_in_another_field():
    outbound_payload = {
        "schema_version": 1,
        "specimen_id": "SP-26278R0001",
        "test_code": "LAB9620",
        "clinical_indication": None,
        # MRN smuggled into a loosely validated field
        "received_at": "3124461",
    }
    with pytest.raises(EgressRejected):
        egress_guard(outbound_payload, ["3124461"])


def test_message_without_patient_segment_is_rejected():
    message_without_patient_segment = "\n".join(
        line for line in ORDER_MESSAGE.splitlines() if not line.startswith("PID")
    )
    with pytest.raises(Exception):
        pseudonymise(message_without_patient_segment, now=FIXED_TIME)
