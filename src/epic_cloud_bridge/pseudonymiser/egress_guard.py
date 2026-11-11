"""Egress guard: the last check before JSON leaves the Trust.

Only allowlisted keys with well-formed values pass, and the serialised
JSON must not contain any of the patient's identifying values. Anything
else raises EgressRejected and nothing is sent.
"""

import json
import re

from ..hl7.order_details import TEST_CODE_PATTERN
from ..hl7.parser import Message
from .errors import EgressRejected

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
