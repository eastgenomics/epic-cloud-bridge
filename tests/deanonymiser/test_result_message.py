import pathlib
from datetime import datetime, timezone

import pytest

from epic_cloud_bridge.deanonymiser.errors import ResultOrderMismatch
from epic_cloud_bridge.deanonymiser.result_input import read_cloud_result
from epic_cloud_bridge.deanonymiser.result_message import (
    CONTROL_ID_LENGTH,
    compose_result_message,
    escape_hl7_text,
    new_control_id,
)
from epic_cloud_bridge.hl7.parser import parse
from sample_result import sample_result_json

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[2].joinpath("order_message.txt").read_text()
)
CONTROL_ID = "ECB0000000000000001"
# 10:37:44 UTC in October is 11:37:44 UK summer time
COMPOSED_AT = datetime(2026, 10, 5, 10, 37, 44, tzinfo=timezone.utc)


def compose(cloud_result_json=None, order_message_text=ORDER_MESSAGE):
    cloud_result = read_cloud_result(cloud_result_json or sample_result_json())
    return compose_result_message(
        order_message_text, cloud_result, CONTROL_ID, COMPOSED_AT
    )


def segment_lines(result_message_text):
    return result_message_text.split("\r")


def order_segment_line(segment_name):
    for line in ORDER_MESSAGE.splitlines():
        if line.startswith(segment_name + "|"):
            return line
    raise LookupError(segment_name)


def test_header_identifies_a_result_for_epic():
    # 10:37:44 UTC is 11:37:44 UK summer time; T (test) copied from the order
    assert segment_lines(compose())[0] == (
        "MSH|^~\\&|Genomics|218|Epic|Results|20261005113744||ORU^R01|"
        f"{CONTROL_ID}|T|2.5.1|||AL|AL"
    )


def test_production_order_gets_a_production_result():
    production_order = ORDER_MESSAGE.replace("|564480.319|T|", "|564480.319|P|")
    result_message = parse(compose(order_message_text=production_order))
    header_segment = result_message.single_segment("MSH")
    assert result_message.get_value(header_segment, 11) == "P"


def test_patient_segment_is_copied_verbatim_from_the_order():
    assert segment_lines(compose())[1] == order_segment_line("PID")


def test_order_segments_are_copied_with_result_fields_filled_in():
    result_message = parse(compose())
    common_order_segment = result_message.single_segment("ORC")
    observation_request_segment = result_message.single_segment("OBR")

    assert result_message.get_value(common_order_segment, 1) == "RE"
    assert result_message.get_value(common_order_segment, 2, 1) == "742725"
    assert (
        result_message.get_value(common_order_segment, 4) == "SP-26278R0001"
    )
    assert (
        result_message.get_value(observation_request_segment, 3, 1)
        == "100080162"
    )
    assert (
        result_message.get_value(observation_request_segment, 22)
        == "20261005113744"
    )
    assert result_message.get_value(observation_request_segment, 25) == "F"

    order_line = order_segment_line("ORC")
    assert segment_lines(compose())[2] == "ORC|RE" + order_line[len("ORC|NW"):]


def test_order_only_segments_are_not_sent_back():
    segment_names = [line[:3] for line in segment_lines(compose())]
    assert segment_names[:4] == ["MSH", "PID", "ORC", "OBR"]
    assert set(segment_names[4:]) == {"OBX"}


def test_one_observation_per_report_line_in_report_order():
    result_message = parse(compose())
    observations = [
        (
            result_message.get_value(observation_segment, 1),
            result_message.get_value(observation_segment, 3, 1),
            result_message.get_value(observation_segment, 5),
        )
        for observation_segment in result_message.all_segments("OBX")
    ]
    assert observations == [
        ("1", "5067", "Genetic diagnosis not identified"),
        (
            "2",
            "5068",
            "No pathogenic variants were detected in the CEN panel "
            "(detailed below).",
        ),
        ("3", "5069", "This result does not exclude a genetic diagnosis."),
        (
            "4",
            "5298",
            "Targeted sequencing of the coding regions of genes by NGS.",
        ),
        ("5", "5298", ""),
        (
            "6",
            "5298",
            "This patient was assessed for variants in the CEN gene panel.",
        ),
        ("7", "7195", "Automated Bioinformatics Analysis"),
    ]


def test_observation_layout_matches_the_epic_example():
    first_observation_line = segment_lines(compose())[4]
    assert first_observation_line == (
        "OBX|1|ST|5067^GLH RESULT SUMMARY^LRRBEAKER^^^^^^GLH RESULT SUMMARY|1|"
        "Genetic diagnosis not identified||||||F||||||||||||"
        "NHS EAST GENOMIC LABORATORY HUB (699M0)^D^^^^LLB BEAKER^LLB BEAKER^^^184|"
        "CAMBRIDGE UNIVERSITY TRUST^ADDENBROOKE'S HOSPITAL^CAMBRIDGE^^CB2 0QQ"
        "^ENG^B^^CAMBRIDGESHIRE"
    )


def test_delimiters_in_report_text_are_escaped_and_read_back_unchanged():
    tricky_text = "BRCA1|BRCA2 ^ c.68_69del & p.(Glu23fs) ~ C:\\data"
    result_message_text = compose(sample_result_json(result=tricky_text))
    result_message = parse(result_message_text)

    result_observation = result_message.all_segments("OBX")[1]
    assert len(result_observation) == 25  # no extra fields from the '|'
    assert result_message.get_value(result_observation, 5) == tricky_text


@pytest.mark.parametrize(
    "plain_text, escaped_text",
    [
        ("a|b", "a\\F\\b"),
        ("a^b", "a\\S\\b"),
        ("a&b", "a\\T\\b"),
        ("a~b", "a\\R\\b"),
        ("a\\b", "a\\E\\b"),
        ("\\F\\", "\\E\\F\\E\\"),  # an escape sequence is not left as-is
    ],
)
def test_hl7_delimiters_are_escaped(plain_text, escaped_text):
    assert escape_hl7_text(plain_text) == escaped_text


def test_result_for_another_specimen_is_refused():
    other_specimen_result = read_cloud_result(
        sample_result_json(specimen_id="SP-26278R0002")
    )
    with pytest.raises(ResultOrderMismatch):
        compose_result_message(
            ORDER_MESSAGE, other_specimen_result, CONTROL_ID, COMPOSED_AT
        )


def test_result_for_another_test_is_refused():
    other_test_result = read_cloud_result(sample_result_json(test_code="R135.1"))
    with pytest.raises(ResultOrderMismatch):
        compose_result_message(
            ORDER_MESSAGE, other_test_result, CONTROL_ID, COMPOSED_AT
        )


def test_order_with_unusual_delimiters_is_refused():
    order_with_other_delimiters = ORDER_MESSAGE.replace(
        "MSH|^~\\&|", "MSH|^~\\#|", 1
    )
    with pytest.raises(ValueError):
        compose(order_message_text=order_with_other_delimiters)


def test_control_ids_are_unique_and_fit_in_msh_10():
    control_ids = {new_control_id() for _ in range(1000)}
    assert len(control_ids) == 1000
    assert all(
        len(control_id) == CONTROL_ID_LENGTH for control_id in control_ids
    )
