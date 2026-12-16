"""Reading a released result that comes back from the cloud.

The output collector in AWS puts one JSON document per released result
on the egress queue. It carries only pseudonymised identifiers - the
same specimen ID and test code the pseudonymiser sent out - plus the
sequencing run and the report text:

    {
        "schema_version": 1,
        "specimen_id": "SP-26278R0001",
        "test_code": "R134.1",
        "run_id": "260126_A01303_0697_AHJF7LDRX7",
        "result_status": "F",
        "result_summary": "Genetic diagnosis not identified",
        "result": "No pathogenic variants were detected ...",
        "implications": "This result does not exclude ...",
        "test_methodology": "First paragraph\\n\\nSecond paragraph"
    }

Everything fails closed: an unknown key, a missing key or a value in the
wrong format raises InvalidResult and nothing is sent to Epic.
"""

import json
import re
from dataclasses import dataclass

from ..hl7.order_details import TEST_CODE_PATTERN
from ..pseudonymiser.egress_guard import SPECIMEN_ID_PATTERN
from .errors import InvalidResult

RESULT_SCHEMA_VERSION = 1

# Illumina run folder name: date, instrument, run number, flow cell,
# e.g. 260126_A01303_0697_AHJF7LDRX7
RUN_ID_PATTERN = re.compile(r"[0-9]{6}_[A-Z0-9]+_[0-9]{4}_[A-Z0-9]+")

# v1 sends final results only. Corrections (C) need the superseded
# message to be looked up and are not supported yet.
ACCEPTED_RESULT_STATUSES = {"F"}

REPORT_TEXT_KEYS = (
    "result_summary",
    "result",
    "implications",
    "test_methodology",
)
EXPECTED_KEYS = {
    "schema_version",
    "specimen_id",
    "test_code",
    "run_id",
    "result_status",
    *REPORT_TEXT_KEYS,
}

# Report text may hold line breaks and tabs. Any other control character
# is refused: the MLLP framing bytes (0x0B, 0x1C) and the HL7 segment
# separator (0x0D) must never reach the message.
FORBIDDEN_CHARACTER_PATTERN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass(frozen=True)
class CloudResult:
    specimen_id: str
    test_code: str
    run_id: str
    result_status: str
    result_summary: str
    result: str
    implications: str
    test_methodology: str

    def report_lines(self, report_text_key: str) -> list[str]:
        """One entry per line of a report section; blank lines kept."""
        return getattr(self, report_text_key).split("\n")


def read_cloud_result(result_json: str) -> CloudResult:
    """Validate a result JSON document from the egress queue."""
    try:
        result_document = json.loads(result_json)
    except json.JSONDecodeError as decode_error:
        raise InvalidResult("result is not valid JSON") from decode_error
    if not isinstance(result_document, dict):
        raise InvalidResult("result is not a JSON object")

    unexpected_keys = set(result_document) - EXPECTED_KEYS
    missing_keys = EXPECTED_KEYS - set(result_document)
    if unexpected_keys or missing_keys:
        raise InvalidResult(
            f"keys not allowed={sorted(unexpected_keys)} "
            f"missing={sorted(missing_keys)}"
        )

    if result_document["schema_version"] != RESULT_SCHEMA_VERSION:
        raise InvalidResult("unsupported schema_version")

    for key in EXPECTED_KEYS - {"schema_version"}:
        if not isinstance(result_document[key], str):
            raise InvalidResult(f"'{key}' must be text")

    identifier_checks = {
        "specimen_id": SPECIMEN_ID_PATTERN,
        "test_code": TEST_CODE_PATTERN,
        "run_id": RUN_ID_PATTERN,
    }
    for key, pattern in identifier_checks.items():
        if not pattern.fullmatch(result_document[key]):
            # don't echo the value: it came from outside the Trust
            raise InvalidResult(f"'{key}' is not in the expected format")

    if result_document["result_status"] not in ACCEPTED_RESULT_STATUSES:
        raise InvalidResult("result_status not supported")

    report_texts = {}
    for report_text_key in REPORT_TEXT_KEYS:
        report_text = result_document[report_text_key].replace("\r\n", "\n")
        if FORBIDDEN_CHARACTER_PATTERN.search(report_text):
            raise InvalidResult(
                f"'{report_text_key}' contains a control character"
            )
        if not report_text.strip():
            raise InvalidResult(f"'{report_text_key}' is empty")
        report_texts[report_text_key] = report_text

    return CloudResult(
        specimen_id=result_document["specimen_id"],
        test_code=result_document["test_code"],
        run_id=result_document["run_id"],
        result_status=result_document["result_status"],
        **report_texts,
    )
