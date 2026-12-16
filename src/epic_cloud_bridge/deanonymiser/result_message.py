"""Composing the ORU^R01 result message sent back to Epic.

The patient and order segments are copied from the original Epic order
so nothing about the patient is re-derived or typed in again:

    MSH  new header; processing ID (test/production) copied from the order
    PID  copied verbatim from the order
    ORC  copied from the order, order control NW -> RE (results)
    OBR  copied from the order, results time (OBR-22) and result
         status (OBR-25) filled in
    OBX  one per line of report text, then "analysed by"

Layout, observation codes and performing laboratory follow the Epic
test result in formatted_message.txt.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from ..hl7.order_details import get_test_code
from ..hl7.parser import Message, parse
from .errors import ResultOrderMismatch
from .result_input import CloudResult

FIELD_SEPARATOR = "|"
ENCODING_CHARACTERS = "^~\\&"
SEGMENT_SEPARATOR = "\r"

# Header values copied from the Epic test result; confirm with the TIE
# team before go-live.
SENDING_APPLICATION = "Genomics"  # MSH-3
SENDING_FACILITY = "218"  # MSH-4
RECEIVING_APPLICATION = "Epic"  # MSH-5
RECEIVING_FACILITY = "Results"  # MSH-6
RESULT_MESSAGE_TYPE = "ORU^R01"  # MSH-9
HL7_VERSION = "2.5.1"  # MSH-12
ACCEPTED_PROCESSING_IDS = {"P", "T", "D"}  # production, test, debug

RESULTS_ORDER_CONTROL_CODE = "RE"  # ORC-1: observations to follow

PERFORMING_ORGANISATION = (  # OBX-23
    "NHS EAST GENOMIC LABORATORY HUB (699M0)^D^^^^LLB BEAKER^LLB BEAKER^^^184"
)
PERFORMING_ORGANISATION_ADDRESS = (  # OBX-24
    "CAMBRIDGE UNIVERSITY TRUST^ADDENBROOKE'S HOSPITAL^CAMBRIDGE^^CB2 0QQ"
    "^ENG^B^^CAMBRIDGESHIRE"
)

# Epic timestamps are local UK time.
EPIC_TIME_ZONE = ZoneInfo("Europe/London")
HL7_TIMESTAMP_FORMAT = "%Y%m%d%H%M%S"

# MSH-10 is at most 20 characters in HL7 2.5.1.
CONTROL_ID_PREFIX = "ECB"
CONTROL_ID_LENGTH = 20

HL7_ESCAPE_SEQUENCES = {
    "\\": "\\E\\",
    "|": "\\F\\",
    "^": "\\S\\",
    "&": "\\T\\",
    "~": "\\R\\",
}


@dataclass(frozen=True)
class ReportObservation:
    code: str
    name: str
    sub_id: str  # OBX-4

    def identifier(self) -> str:
        """OBX-3, e.g. 5067^GLH RESULT SUMMARY^LRRBEAKER^^^^^^GLH RESULT SUMMARY"""
        return f"{self.code}^{self.name}^LRRBEAKER^^^^^^{self.name}"


# Report section of the cloud result -> Epic observation, in report order.
REPORT_OBSERVATIONS = {
    "result_summary": ReportObservation("5067", "GLH RESULT SUMMARY", "1"),
    "result": ReportObservation("5068", "GLH RESULT", "1"),
    "implications": ReportObservation("5069", "GLH IMPLICATIONS", "1"),
    "test_methodology": ReportObservation(
        "5298", "GLH TEST METHODOLOGY", "1"
    ),
}
ANALYSED_BY_OBSERVATION = ReportObservation("7195", "GLH ANALYSED BY", "")
ANALYSED_BY_TEXT = "Automated Bioinformatics Analysis"


def new_control_id() -> str:
    """A unique MSH-10 for an outgoing message."""
    random_part_length = CONTROL_ID_LENGTH - len(CONTROL_ID_PREFIX)
    return CONTROL_ID_PREFIX + uuid.uuid4().hex[:random_part_length].upper()


def escape_hl7_text(text: str) -> str:
    """Escape HL7 delimiters in free text, e.g. '|' becomes \\F\\."""
    return re.sub(
        r"[\\|^&~]",
        lambda match: HL7_ESCAPE_SEQUENCES[match.group()],
        text,
    )


def set_field(segment: list[str], field_number: int, value: str) -> None:
    """Set a field of a non-MSH segment, adding empty fields if needed."""
    while len(segment) <= field_number:
        segment.append("")
    segment[field_number] = value


def build_header_segment(
    processing_id: str, control_id: str, timestamp: str
) -> list[str]:
    # For MSH, list position N holds MSH-(N+1): MSH-1 is the separator.
    header_segment = ["MSH", ENCODING_CHARACTERS] + [""] * 14
    header_segment[2] = SENDING_APPLICATION  # MSH-3
    header_segment[3] = SENDING_FACILITY  # MSH-4
    header_segment[4] = RECEIVING_APPLICATION  # MSH-5
    header_segment[5] = RECEIVING_FACILITY  # MSH-6
    header_segment[6] = timestamp  # MSH-7
    header_segment[8] = RESULT_MESSAGE_TYPE  # MSH-9
    header_segment[9] = control_id  # MSH-10
    header_segment[10] = processing_id  # MSH-11
    header_segment[11] = HL7_VERSION  # MSH-12
    header_segment[14] = "AL"  # MSH-15 accept acknowledgement: always
    header_segment[15] = "AL"  # MSH-16 application acknowledgement: always
    return header_segment


def build_observation_segment(
    set_id: int,
    observation: ReportObservation,
    value: str,
    result_status: str,
) -> list[str]:
    observation_segment = ["OBX"]
    set_field(observation_segment, 1, str(set_id))
    set_field(observation_segment, 2, "ST")  # string value
    set_field(observation_segment, 3, observation.identifier())
    set_field(observation_segment, 4, observation.sub_id)
    set_field(observation_segment, 5, escape_hl7_text(value))
    set_field(observation_segment, 11, result_status)
    set_field(observation_segment, 23, PERFORMING_ORGANISATION)
    set_field(observation_segment, 24, PERFORMING_ORGANISATION_ADDRESS)
    return observation_segment


def build_observation_segments(cloud_result: CloudResult) -> list[list[str]]:
    observation_values = [
        (observation, report_line)
        for report_text_key, observation in REPORT_OBSERVATIONS.items()
        for report_line in cloud_result.report_lines(report_text_key)
    ]
    observation_values.append((ANALYSED_BY_OBSERVATION, ANALYSED_BY_TEXT))
    return [
        build_observation_segment(
            set_id, observation, value, cloud_result.result_status
        )
        for set_id, (observation, value) in enumerate(
            observation_values, start=1
        )
    ]


def check_order_matches_result(
    order_message: Message, cloud_result: CloudResult
) -> None:
    """Refuse to compose if the order is not the one the result is for."""
    common_order_segment = order_message.single_segment("ORC")
    order_specimen_id = order_message.get_value(common_order_segment, 4, 1)
    if order_specimen_id != cloud_result.specimen_id:
        raise ResultOrderMismatch("order specimen differs from result")
    if get_test_code(order_message) != cloud_result.test_code:
        raise ResultOrderMismatch("order test code differs from result")


def compose_result_message(
    order_message_text: str,
    cloud_result: CloudResult,
    control_id: str,
    composed_at: datetime,
) -> str:
    """Build the ORU^R01 for a result from the Epic order it answers."""
    order_message = parse(order_message_text)
    order_encoding_characters = (
        order_message.component_separator
        + order_message.repetition_separator
        + order_message.escape_character
        + order_message.subcomponent_separator
    )
    if (
        order_message.field_separator != FIELD_SEPARATOR
        or order_encoding_characters != ENCODING_CHARACTERS
    ):
        # segments are copied verbatim, so the delimiters must match ours
        raise ValueError("order message uses non-standard delimiters")
    check_order_matches_result(order_message, cloud_result)

    order_header_segment = order_message.single_segment("MSH")
    processing_id = order_message.get_value(order_header_segment, 11)
    if processing_id not in ACCEPTED_PROCESSING_IDS:
        raise ValueError("order message has no valid processing ID")

    timestamp = composed_at.astimezone(EPIC_TIME_ZONE).strftime(
        HL7_TIMESTAMP_FORMAT
    )

    patient_segment = list(order_message.single_segment("PID"))
    common_order_segment = list(order_message.single_segment("ORC"))
    set_field(common_order_segment, 1, RESULTS_ORDER_CONTROL_CODE)
    observation_request_segment = list(order_message.single_segment("OBR"))
    set_field(observation_request_segment, 22, timestamp)  # results time
    set_field(observation_request_segment, 25, cloud_result.result_status)

    result_segments = [
        build_header_segment(processing_id, control_id, timestamp),
        patient_segment,
        common_order_segment,
        observation_request_segment,
        *build_observation_segments(cloud_result),
    ]
    return SEGMENT_SEPARATOR.join(
        FIELD_SEPARATOR.join(segment) for segment in result_segments
    )
