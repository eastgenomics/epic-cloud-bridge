"""Pseudonymiser + egress guard.

Takes an inbound Epic order (ORM^O01 / OML^O21) and returns:
  * outbound_json     - allowlisted, PID-free JSON that may leave the Trust
  * order_index_entry - specimen <-> PID mapping that must stay on-prem
                        (verbatim PID/ORC/OBR so the result composer can
                        rebuild ORU^R01 without re-deriving anything)

Everything fails closed: anything unexpected raises, nothing is emitted.

HL7 segments used:
  MSH - message header (message type, control ID)
  PID - patient identification (MRN, name, date of birth)
  ORC - common order (order control code, placer order ID, specimen ID)
  OBR - observation request (filler order ID)
  NTE - notes and comments (test code, e.g. R134.1)
"""

import json
import re
from datetime import datetime, timezone

from .hl7parse import Message, parse
from .order_details import TEST_CODE_PATTERN, get_test_code

ACCEPTED_MESSAGE_TYPES = {("ORM", "O01"), ("OML", "O21")}
ACCEPTED_ORDER_CONTROL_CODES = {"NW"}  # v1: new orders only

SPECIMEN_ID_PATTERN = re.compile(r"^SP-\d{5}R\d{4}$")

# Minimum length for an identifying value to be checked for in the
# outbound JSON; shorter values would match by coincidence.
MINIMUM_IDENTIFIER_LENGTH = 3

# Outbound key -> check its value must pass. The guard rejects any key
# not listed here.
OUTBOUND_ALLOWLIST = {
    "schema_version": lambda value: value == 1,
    "specimen_id": lambda value: bool(SPECIMEN_ID_PATTERN.match(value)),
    "test_code": lambda value: bool(TEST_CODE_PATTERN.fullmatch(value)),
    "received_at": lambda value: isinstance(value, str),
}


class EgressRejected(Exception):
    pass


class UnsupportedMessage(Exception):
    pass


def get_identifying_values(message: Message) -> list[str]:
    """Patient identifiers the guard checks are absent from outbound JSON."""
    patient_segment = message.single_segment("PID")
    identifying_values = [
        message.get_value(patient_segment, 3, 1),  # MRN
        message.get_value(patient_segment, 5, 1),  # surname
        message.get_value(patient_segment, 5, 2),  # given name
        message.get_value(patient_segment, 7),  # date of birth
    ]
    return [
        identifying_value
        for identifying_value in identifying_values
        if identifying_value
        and len(identifying_value) >= MINIMUM_IDENTIFIER_LENGTH
    ]


def egress_guard(
    outbound_payload: dict, identifying_values: list[str]
) -> str:
    """Validate and serialise. Returns JSON string or raises EgressRejected."""
    unexpected_keys = set(outbound_payload) - set(OUTBOUND_ALLOWLIST)
    missing_keys = set(OUTBOUND_ALLOWLIST) - set(outbound_payload)
    if unexpected_keys or missing_keys:
        raise EgressRejected(
            f"keys not allowed={unexpected_keys} missing={missing_keys}"
        )

    for key, value_is_valid in OUTBOUND_ALLOWLIST.items():
        if not value_is_valid(outbound_payload[key]):
            # don't echo the value: it may be the thing we're guarding
            raise EgressRejected(f"value for '{key}' failed validation")

    outbound_json = json.dumps(outbound_payload, sort_keys=True)
    outbound_json_lowercase = outbound_json.lower()
    for identifying_value in identifying_values:
        if identifying_value.lower() in outbound_json_lowercase:
            raise EgressRejected("identifying value found in payload")

    return outbound_json


def pseudonymise(
    raw_message: str, now: datetime | None = None
) -> tuple[str, dict]:
    """Split an inbound order into outbound JSON and an on-prem index entry."""
    message = parse(raw_message)

    header_segment = message.single_segment("MSH")
    message_type = (
        message.get_value(header_segment, 9, 1),
        message.get_value(header_segment, 9, 2),
    )
    if message_type not in ACCEPTED_MESSAGE_TYPES:
        raise UnsupportedMessage(f"message type {'^'.join(message_type)}")

    common_order_segment = message.single_segment("ORC")
    observation_request_segment = message.single_segment("OBR")
    patient_segment = message.single_segment("PID")

    order_control_code = message.get_value(common_order_segment, 1)
    if order_control_code not in ACCEPTED_ORDER_CONTROL_CODES:
        raise UnsupportedMessage(f"order control {order_control_code}")

    try:
        test_code = get_test_code(message)
    except ValueError as test_code_error:
        raise UnsupportedMessage(str(test_code_error)) from test_code_error

    specimen_id = message.get_value(common_order_segment, 4, 1)
    received_at = (now or datetime.now(timezone.utc)).isoformat(
        timespec="seconds"
    )

    outbound_payload = {
        "schema_version": 1,
        "specimen_id": specimen_id,
        "test_code": test_code,
        "received_at": received_at,
    }
    outbound_json = egress_guard(
        outbound_payload, get_identifying_values(message)
    )

    field_separator = message.field_separator
    order_index_entry = {
        "specimen_id": specimen_id,
        "mrn": message.get_value(patient_segment, 3, 1),
        "filler_order_id": message.get_value(
            observation_request_segment, 3, 1
        ),
        "placer_order_id": message.get_value(common_order_segment, 2, 1),
        "message_control_id": message.get_value(header_segment, 10),
        "received_at": received_at,
        # verbatim segments for the result composer
        "pid_segment": field_separator.join(patient_segment),
        "orc_segment": field_separator.join(common_order_segment),
        "obr_segment": field_separator.join(observation_request_segment),
    }
    return outbound_json, order_index_entry
