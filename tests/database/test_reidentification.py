import pytest

from epic_cloud_bridge.database import OrderNotFound
from epic_cloud_bridge.database.reidentification import find_current_order
from sample_data import (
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

