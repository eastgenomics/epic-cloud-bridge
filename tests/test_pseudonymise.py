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
        "test_code": "R134.1",
        "received_at": "2026-10-05T10:20:00+00:00",
    }
    identifiers_that_must_not_leave = (
        "3124461",  # MRN
        "PENGUIN",  # surname
        "20260915",  # date of birth
        "100080162",  # Beaker filler order ID
        "742725",  # Epic placer order ID
        "LAB9620",  # Beaker procedure code, no longer used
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
        ("Variant Interface Information^R134.1", "Some free text"),  # no code
        ("^R134.1", "^R134"),  # no digit after the dot
        ("^R134.1", "^R134.12"),  # two digits after the dot
        ("^R134.1", "^r134.1"),  # lower case
        ("^R134.1", "^PENGUIN"),  # not a code at all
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
        "test_code": "R134.1",
        # MRN smuggled into a loosely validated field
        "received_at": "3124461",
    }
    with pytest.raises(EgressRejected):
        egress_guard(outbound_payload, ["3124461"])


def test_guard_rejects_malformed_test_code():
    outbound_payload = {
        "schema_version": 1,
        "specimen_id": "SP-26278R0001",
        "test_code": "LAB9620",
        "received_at": "2026-10-05T10:20:00+00:00",
    }
    with pytest.raises(EgressRejected):
        egress_guard(outbound_payload, [])


def test_message_with_two_test_codes_is_rejected():
    note_line = "NTE|1||Variant Interface Information^R134.1"
    message_with_two_test_codes = ORDER_MESSAGE.replace(
        note_line, note_line + "\nNTE|2||Variant Interface Information^R135.1"
    )
    with pytest.raises(UnsupportedMessage):
        pseudonymise(message_with_two_test_codes, now=FIXED_TIME)


def test_message_without_patient_segment_is_rejected():
    message_without_patient_segment = "\n".join(
        line for line in ORDER_MESSAGE.splitlines() if not line.startswith("PID")
    )
    with pytest.raises(Exception):
        pseudonymise(message_without_patient_segment, now=FIXED_TIME)
