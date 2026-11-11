import pathlib

import pytest

from epic_cloud_bridge.hl7.order_details import (
    extract_order_details,
    get_test_code,
    hl7_date_to_iso,
)
from epic_cloud_bridge.hl7.parser import parse

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[2].joinpath("order_message.txt").read_text()
)


def test_order_fields_are_read_from_the_epic_positions():
    order_details = extract_order_details(parse(ORDER_MESSAGE))
    assert order_details.medical_record_number == "3124461"
    assert order_details.assigning_authority == "CUH"
    assert order_details.identifier_type == "MR"
    assert order_details.family_name == "NMD"
    assert order_details.given_name == "PENGUIN"
    assert order_details.date_of_birth == "2026-09-15"
    assert order_details.sex == "M"
    assert order_details.placer_order_number == "742725"  # ORC-2
    assert order_details.specimen_number == "SP-26278R0001"  # ORC-4
    assert order_details.filler_order_number == "100080162"  # OBR-3
    assert order_details.test_code == "R134.1"  # labelled NTE
    assert order_details.specimen_type == "DNA"  # ZSP-3


def test_missing_required_field_is_rejected():
    order_without_filler_number = ORDER_MESSAGE.replace("100080162^Beaker", "")
    with pytest.raises(ValueError):
        extract_order_details(parse(order_without_filler_number))


@pytest.mark.parametrize(
    "test_code", ["R134.1", "R1.0", "R12345.9", "R134.12"]
)
def test_valid_test_codes_are_accepted(test_code):
    order_with_test_code = ORDER_MESSAGE.replace("^R134.1", f"^{test_code}")
    assert get_test_code(parse(order_with_test_code)) == test_code


@pytest.mark.parametrize(
    "replacement_note",
    [
        "Variant Interface Information^R134",  # no digit after the dot
        "Variant Interface Information^R134.1a",  # letter after the digits
        "Variant Interface Information^R.1",  # no digits before the dot
        "Variant Interface Information^",  # empty
        "Variant Interface Information^LAB9620",  # Beaker procedure code
        "Some other comment^R134.1",  # wrong label: code ignored
    ],
)
def test_invalid_or_missing_test_code_is_rejected(replacement_note):
    order_with_bad_note = ORDER_MESSAGE.replace(
        "Variant Interface Information^R134.1", replacement_note
    )
    with pytest.raises(ValueError):
        get_test_code(parse(order_with_bad_note))


def test_order_without_zsp_segment_has_no_specimen_type():
    order_without_zsp = "\n".join(
        line for line in ORDER_MESSAGE.splitlines() if not line.startswith("ZSP")
    )
    assert extract_order_details(parse(order_without_zsp)).specimen_type is None


@pytest.mark.parametrize(
    "hl7_date, iso_date",
    [
        ("20260915", "2026-09-15"),
        ("202609151030", "2026-09-15"),  # time part dropped
        ("", None),
    ],
)
def test_hl7_dates_are_converted_to_iso(hl7_date, iso_date):
    assert hl7_date_to_iso(hl7_date) == iso_date
