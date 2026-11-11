import json
import pathlib
from datetime import datetime, timezone

import pytest

from epic_cloud_bridge.database import OrderNotFound, open_database
from epic_cloud_bridge.database.analyses import (
    set_analysis_run,
    start_new_analysis,
)
from epic_cloud_bridge.database.incoming_messages import (
    record_incoming_message,
)
from epic_cloud_bridge.database.orders import register_order
from epic_cloud_bridge.database.reidentification import find_current_order
from epic_cloud_bridge.deanonymiser import (
    InvalidResult,
    ResultAlreadySent,
    RunMismatch,
    deanonymise,
)
from epic_cloud_bridge.hl7.parser import parse
from sample_result import SAMPLE_RESULT, sample_result_json

ORDER_MESSAGE = (
    pathlib.Path(__file__).parents[2].joinpath("order_message.txt").read_text()
)
COMPOSED_AT = datetime(2026, 10, 5, 10, 37, 44, tzinfo=timezone.utc)
SPECIMEN_ID = SAMPLE_RESULT["specimen_id"]
TEST_CODE = SAMPLE_RESULT["test_code"]
RUN_ID = SAMPLE_RESULT["run_id"]


@pytest.fixture
def connection(tmp_path):
    with open_database(tmp_path / "results.sqlite") as opened_connection:
        yield opened_connection


@pytest.fixture
def order_message_row(connection):
    """The sample order, received and registered."""
    incoming_message = record_incoming_message(connection, ORDER_MESSAGE)
    register_order(connection, incoming_message["incoming_message_id"])
    return incoming_message


def count_result_messages(connection):
    return connection.execute(
        "SELECT COUNT(*) FROM outgoing_message WHERE message_type = 'ORU^R01'"
    ).fetchone()[0]


def current_order(connection):
    return find_current_order(connection, SPECIMEN_ID, TEST_CODE)


def test_result_becomes_a_pending_message_for_the_right_patient(
    connection, order_message_row
):
    outgoing_message = deanonymise(
        connection, sample_result_json(), composed_at=COMPOSED_AT
    )

    assert outgoing_message["status"] == "pending"
    assert outgoing_message["attempts"] == 0
    assert outgoing_message["message_type"] == "ORU^R01"
    assert outgoing_message["result_status"] == "F"
    assert outgoing_message["analysis_id"] == current_order(connection)[
        "analysis_id"
    ]
    assert outgoing_message["in_response_to_id"] == (
        order_message_row["incoming_message_id"]
    )
    assert json.loads(outgoing_message["message_json"]) == {
        key: value
        for key, value in SAMPLE_RESULT.items()
        if key != "schema_version"
    }

    result_message = parse(outgoing_message["raw_message"])
    header_segment = result_message.single_segment("MSH")
    patient_segment = result_message.single_segment("PID")
    assert result_message.get_value(header_segment, 10) == (
        outgoing_message["control_id"]
    )
    assert result_message.get_value(patient_segment, 3, 1) == "3124461"
    assert result_message.get_value(patient_segment, 5, 1) == "NMD"


def test_first_result_records_the_run_on_the_analysis(
    connection, order_message_row
):
    assert current_order(connection)["run_id"] is None
    deanonymise(connection, sample_result_json(), composed_at=COMPOSED_AT)
    assert current_order(connection)["run_id"] == RUN_ID


def test_redelivered_result_returns_the_message_already_recorded(
    connection, order_message_row
):
    first_message = deanonymise(
        connection, sample_result_json(), composed_at=COMPOSED_AT
    )
    redelivered_message = deanonymise(connection, sample_result_json())

    assert redelivered_message == first_message
    assert count_result_messages(connection) == 1


def test_different_result_for_the_same_analysis_is_refused(
    connection, order_message_row
):
    deanonymise(connection, sample_result_json(), composed_at=COMPOSED_AT)
    with pytest.raises(ResultAlreadySent):
        deanonymise(
            connection,
            sample_result_json(result_summary="Genetic diagnosis identified"),
        )
    assert count_result_messages(connection) == 1


def test_repeat_analysis_can_get_its_own_result(
    connection, order_message_row
):
    deanonymise(connection, sample_result_json(), composed_at=COMPOSED_AT)
    start_new_analysis(
        connection,
        current_order(connection)["test_request_id"],
        analysis_type="repeat",
        reason="failed QC",
    )
    repeat_run_id = "260202_A01303_0701_BHJF7LDRX7"

    repeat_message = deanonymise(
        connection, sample_result_json(run_id=repeat_run_id)
    )

    assert repeat_message["analysis_id"] == current_order(connection)[
        "analysis_id"
    ]
    assert current_order(connection)["run_id"] == repeat_run_id
    assert count_result_messages(connection) == 2


def test_result_from_another_run_is_refused(connection, order_message_row):
    set_analysis_run(
        connection,
        current_order(connection)["analysis_id"],
        "260202_A01303_0701_BHJF7LDRX7",
    )
    with pytest.raises(RunMismatch):
        deanonymise(connection, sample_result_json())
    assert count_result_messages(connection) == 0


def test_result_for_an_unknown_specimen_is_refused(
    connection, order_message_row
):
    with pytest.raises(OrderNotFound):
        deanonymise(
            connection, sample_result_json(specimen_id="SP-00000R0000")
        )
    assert count_result_messages(connection) == 0


def test_invalid_result_changes_nothing(connection, order_message_row):
    with pytest.raises(InvalidResult):
        deanonymise(connection, sample_result_json(surname="PENGUIN"))
    assert count_result_messages(connection) == 0
    assert current_order(connection)["run_id"] is None
