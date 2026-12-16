"""Pseudonymise an inbound Epic order (ORM^O01 / OML^O21).

Returns:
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

import logging
from datetime import datetime, timezone

from ..hl7.order_details import get_test_code
from ..hl7.parser import parse
from .egress_guard import egress_guard, get_identifying_values
from .errors import UnsupportedMessage

ACCEPTED_MESSAGE_TYPES = {("ORM", "O01"), ("OML", "O21")}
ACCEPTED_ORDER_CONTROL_CODES = {"NW"}  # v1: new orders only

logger = logging.getLogger(__name__)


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

    logger.info(
        "order passed the egress guard: specimen %s, test %s",
        specimen_id,
        test_code,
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
