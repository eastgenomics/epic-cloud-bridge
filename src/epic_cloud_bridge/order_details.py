"""Fields of an Epic order message that the results database stores.

Kept on the HL7 side (next to the pseudonymiser) so the database code
never needs to know HL7 field positions.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from .hl7parse import Message

# The test code is the R-code from the genomic test directory, e.g.
# "R134.1". Epic sends it in an NTE segment labelled as below:
#   NTE|1||Variant Interface Information^R134.1
TEST_CODE_PATTERN = re.compile(r"R[0-9]+\.[0-9]+")
TEST_CODE_NOTE_LABEL = "Variant Interface Information"

REQUIRED_ORDER_FIELDS = (
    "medical_record_number",
    "assigning_authority",
    "identifier_type",
    "specimen_number",
    "filler_order_number",
    "test_code",
)


@dataclass
class OrderDetails:
    medical_record_number: str  # PID-3.1
    assigning_authority: str  # PID-3.4
    identifier_type: str  # PID-3.5
    family_name: str  # PID-5.1
    given_name: str  # PID-5.2
    date_of_birth: str | None  # PID-7, as YYYY-MM-DD
    sex: str  # PID-8
    placer_order_number: str  # ORC-2.1
    specimen_number: str  # ORC-4.1
    filler_order_number: str  # OBR-3.1
    test_code: str  # NTE-3.2 of the labelled NTE, e.g. "R134.1"
    specimen_type: str | None  # ZSP-3.2, e.g. "DNA" from "^DNA^"


def hl7_date_to_iso(hl7_date: str) -> str | None:
    """'20260915' -> '2026-09-15'; empty -> None. Time parts are dropped."""
    if not hl7_date:
        return None
    return datetime.strptime(hl7_date[:8], "%Y%m%d").date().isoformat()


def get_test_code(message: Message) -> str:
    """The R-code test code from the labelled NTE segment.

    Free-text NTE segments are ignored. Raises ValueError if there is no
    labelled NTE, more than one, or its code is not in R<digits>.<digits>
    format (e.g. "R134.1").
    """
    test_codes = [
        message.get_value(note_segment, 3, 2)
        for note_segment in message.all_segments("NTE")
        if message.get_value(note_segment, 3, 1) == TEST_CODE_NOTE_LABEL
    ]
    if not test_codes:
        raise ValueError(f"no '{TEST_CODE_NOTE_LABEL}' NTE with a test code")
    if len(test_codes) > 1:
        raise ValueError(f"{len(test_codes)} test codes in NTE segments")

    test_code = test_codes[0]
    if not TEST_CODE_PATTERN.fullmatch(test_code):
        # don't echo the value: free text could hold anything
        raise ValueError("test code is not in R<digits>.<digits> format")
    return test_code


def extract_order_details(message: Message) -> OrderDetails:
    """Pull the stored fields out of a parsed order message.

    Only the first PID-3 identifier is used. Raises ValueError if a
    field the database needs is empty.
    """
    patient_segment = message.single_segment("PID")
    common_order_segment = message.single_segment("ORC")
    observation_request_segment = message.single_segment("OBR")
    specimen_detail_segments = message.all_segments("ZSP")

    specimen_type = None
    if len(specimen_detail_segments) == 1:
        specimen_type = (
            message.get_value(specimen_detail_segments[0], 3, 2) or None
        )

    order_details = OrderDetails(
        medical_record_number=message.get_value(patient_segment, 3, 1),
        assigning_authority=message.get_value(patient_segment, 3, 4),
        identifier_type=message.get_value(patient_segment, 3, 5),
        family_name=message.get_value(patient_segment, 5, 1),
        given_name=message.get_value(patient_segment, 5, 2),
        date_of_birth=hl7_date_to_iso(message.get_value(patient_segment, 7)),
        sex=message.get_value(patient_segment, 8),
        placer_order_number=message.get_value(common_order_segment, 2, 1),
        specimen_number=message.get_value(common_order_segment, 4, 1),
        filler_order_number=message.get_value(
            observation_request_segment, 3, 1
        ),
        test_code=get_test_code(message),
        specimen_type=specimen_type,
    )

    missing_fields = [
        field_name
        for field_name in REQUIRED_ORDER_FIELDS
        if not getattr(order_details, field_name)
    ]
    if missing_fields:
        raise ValueError(f"order message missing {missing_fields}")
    return order_details
