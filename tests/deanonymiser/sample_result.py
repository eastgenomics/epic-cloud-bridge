"""A released result as the cloud sends it back for order_message.txt."""

import json

SAMPLE_RESULT = {
    "schema_version": 1,
    "specimen_id": "SP-26278R0001",
    "test_code": "R134.1",
    "run_id": "260126_A01303_0697_AHJF7LDRX7",
    "result_status": "F",
    "result_summary": "Genetic diagnosis not identified",
    "result": (
        "No pathogenic variants were detected in the CEN panel "
        "(detailed below)."
    ),
    "implications": "This result does not exclude a genetic diagnosis.",
    "test_methodology": (
        "Targeted sequencing of the coding regions of genes by NGS.\n"
        "\n"
        "This patient was assessed for variants in the CEN gene panel."
    ),
}


def sample_result_json(**changed_values) -> str:
    """The sample result as JSON, with some values changed."""
    return json.dumps({**SAMPLE_RESULT, **changed_values})
