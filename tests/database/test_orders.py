import pytest

from epic_cloud_bridge.database import PatientMismatch
from epic_cloud_bridge.database.incoming_messages import (
    record_incoming_message,
)
from epic_cloud_bridge.database.orders import register_order
from sample_data import (
    ORDER_MESSAGE,
    SPECIMEN_NUMBER,
    TEST_CODE,
    count_rows,
    receive_and_register,
)


def test_registering_order_creates_patient_sample_request_and_analysis(
    connection,
):
    _, current_order = receive_and_register(connection)

    assert current_order["family_name"] == "NMD"
    assert current_order["given_name"] == "PENGUIN"
    assert current_order["date_of_birth"] == "2026-09-15"
    assert current_order["nhs_number"] is None
    assert current_order["specimen_number"] == SPECIMEN_NUMBER
    assert current_order["filler_order_number"] == "100080162"
    assert current_order["placer_order_number"] == "742725"
    assert current_order["test_code"] == TEST_CODE
    assert current_order["analysis_type"] == "initial"
    assert current_order["attempt_number"] == 1
    assert current_order["run_id"] is None

    medical_record_number = connection.execute(
        "SELECT identifier, assigning_authority, identifier_type "
        "FROM patient_identifier"
    ).fetchone()
    assert tuple(medical_record_number) == ("3124461", "CUH", "MR")

    specimen_type = connection.execute(
        "SELECT specimen_type FROM sample"
    ).fetchone()[0]
    assert specimen_type == "DNA"


def test_second_order_for_same_specimen_updates_instead_of_duplicating(
    connection,
):
    receive_and_register(connection)
    changed_test_order = ORDER_MESSAGE.replace("564480.319", "564480.999")
    changed_test_order = changed_test_order.replace("^R134.1", "^R134.2")
    _, current_order = receive_and_register(connection, changed_test_order)

    assert current_order["test_code"] == "R134.2"
    for table_name in ("patient", "sample", "test_request", "analysis"):
        assert count_rows(connection, table_name) == 1
    assert count_rows(connection, "incoming_message") == 2


def test_specimen_registered_to_another_patient_is_rejected(connection):
    receive_and_register(connection)
    other_patient_order = ORDER_MESSAGE.replace("3124461", "9999999")
    other_patient_order = other_patient_order.replace(
        "564480.319", "564480.888"
    )
    with pytest.raises(PatientMismatch):
        receive_and_register(connection, other_patient_order)
    # the failed registration wrote nothing
    assert count_rows(connection, "patient") == 1


def test_order_missing_required_field_is_rejected(connection):
    order_without_specimen = ORDER_MESSAGE.replace(SPECIMEN_NUMBER, "")
    incoming_message = record_incoming_message(
        connection, order_without_specimen
    )
    with pytest.raises(ValueError):
        register_order(connection, incoming_message["incoming_message_id"])
    assert count_rows(connection, "patient") == 0
