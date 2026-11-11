import json

import pytest

from epic_cloud_bridge.deanonymiser.errors import InvalidResult
from epic_cloud_bridge.deanonymiser.result_input import read_cloud_result
from sample_result import SAMPLE_RESULT, sample_result_json


def test_valid_result_is_read():
    cloud_result = read_cloud_result(sample_result_json())
    assert cloud_result.specimen_id == "SP-26278R0001"
    assert cloud_result.test_code == "R134.1"
    assert cloud_result.run_id == "260126_A01303_0697_AHJF7LDRX7"
    assert cloud_result.result_status == "F"
    assert cloud_result.report_lines("test_methodology") == [
        "Targeted sequencing of the coding regions of genes by NGS.",
        "",
        "This patient was assessed for variants in the CEN gene panel.",
    ]


def test_windows_line_endings_are_accepted():
    cloud_result = read_cloud_result(
        sample_result_json(test_methodology="first line\r\nsecond line")
    )
    assert cloud_result.report_lines("test_methodology") == [
        "first line",
        "second line",
    ]


def test_unknown_key_is_rejected():
    with pytest.raises(InvalidResult):
        read_cloud_result(sample_result_json(surname="PENGUIN"))


@pytest.mark.parametrize("missing_key", sorted(SAMPLE_RESULT))
def test_missing_key_is_rejected(missing_key):
    result_without_key = {
        key: value
        for key, value in SAMPLE_RESULT.items()
        if key != missing_key
    }
    with pytest.raises(InvalidResult):
        read_cloud_result(json.dumps(result_without_key))


@pytest.mark.parametrize(
    "changed_values",
    [
        {"schema_version": 2},
        {"specimen_id": "PENGUIN"},
        {"specimen_id": "SP-26278R0001 "},  # trailing space
        {"test_code": "R134"},
        {"test_code": "LAB9620"},
        {"run_id": "not a run"},
        {"run_id": 260126},  # not text
        {"result_status": "P"},  # preliminary not supported
        {"result_status": "C"},  # corrections not supported yet
        {"result_summary": ""},
        {"implications": "   \n  "},  # whitespace only
    ],
)
def test_badly_formed_values_are_rejected(changed_values):
    with pytest.raises(InvalidResult):
        read_cloud_result(sample_result_json(**changed_values))


@pytest.mark.parametrize(
    "control_character",
    [
        "\x0b",  # MLLP start of block
        "\x1c",  # MLLP end of block
        "\r",  # HL7 segment separator
        "\x00",
    ],
)
def test_control_characters_in_report_text_are_rejected(control_character):
    with pytest.raises(InvalidResult):
        read_cloud_result(
            sample_result_json(result=f"before{control_character}after")
        )


@pytest.mark.parametrize("result_json", ["not json", "[1, 2]", "null"])
def test_result_that_is_not_a_json_object_is_rejected(result_json):
    with pytest.raises(InvalidResult):
        read_cloud_result(result_json)
