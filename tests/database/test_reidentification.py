import pytest

from epic_cloud_bridge.database import OrderNotFound
from epic_cloud_bridge.database.analyses import set_analysis_run
from epic_cloud_bridge.database.reidentification import find_current_order
from sample_data import (
    RUN_ID,
    SPECIMEN_NUMBER,
    TEST_CODE,
    UNKNOWN_SPECIMEN_NUMBER,
    receive_and_register,
)


def test_registered_order_is_found_by_specimen_and_test(connection):
    _, registered_order = receive_and_register(connection)
    found_order = find_current_order(connection, SPECIMEN_NUMBER, TEST_CODE)
    assert found_order == registered_order


def test_unknown_specimen_is_not_found(connection):
    receive_and_register(connection)
    with pytest.raises(OrderNotFound):
        find_current_order(connection, UNKNOWN_SPECIMEN_NUMBER, TEST_CODE)


def test_wrong_test_code_is_not_found(connection):
    receive_and_register(connection)
    with pytest.raises(OrderNotFound):
        find_current_order(connection, SPECIMEN_NUMBER, "R999.9")


def test_lookup_can_require_a_specific_run(connection):
    _, current_order = receive_and_register(connection)
    set_analysis_run(connection, current_order["analysis_id"], RUN_ID)

    found_order = find_current_order(
        connection, SPECIMEN_NUMBER, TEST_CODE, run_id=RUN_ID
    )
    assert found_order["run_id"] == RUN_ID
    with pytest.raises(OrderNotFound):
        find_current_order(
            connection, SPECIMEN_NUMBER, TEST_CODE, run_id="another_run"
        )
