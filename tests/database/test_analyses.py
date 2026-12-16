import sqlite3

import pytest

from epic_cloud_bridge.database.analyses import (
    set_analysis_run,
    start_new_analysis,
)
from epic_cloud_bridge.database.reidentification import find_current_order
from sample_data import RUN_ID, SPECIMEN_NUMBER, TEST_CODE, receive_and_register


def test_run_id_can_be_recorded_on_an_analysis(connection):
    _, current_order = receive_and_register(connection)
    set_analysis_run(connection, current_order["analysis_id"], RUN_ID)

    found_order = find_current_order(connection, SPECIMEN_NUMBER, TEST_CODE)
    assert found_order["run_id"] == RUN_ID


def test_repeat_analysis_supersedes_the_current_one(connection):
    _, current_order = receive_and_register(connection)
    repeat_analysis_id = start_new_analysis(
        connection,
        current_order["test_request_id"],
        analysis_type="repeat",
        reason="low coverage",
        run_id=RUN_ID,
    )

    found_order = find_current_order(connection, SPECIMEN_NUMBER, TEST_CODE)
    assert found_order["analysis_id"] == repeat_analysis_id
    assert found_order["attempt_number"] == 2
    assert found_order["analysis_type"] == "repeat"

    superseded_analysis = connection.execute(
        "SELECT is_current, analysis_id FROM analysis WHERE analysis_id = ?",
        (current_order["analysis_id"],),
    ).fetchone()
    assert superseded_analysis["is_current"] == 0

    repeat_analysis = connection.execute(
        "SELECT supersedes_id FROM analysis WHERE analysis_id = ?",
        (repeat_analysis_id,),
    ).fetchone()
    assert repeat_analysis["supersedes_id"] == current_order["analysis_id"]


def test_two_current_analyses_for_one_request_are_impossible(connection):
    _, current_order = receive_and_register(connection)
    with pytest.raises(sqlite3.IntegrityError):
        with connection:
            connection.execute(
                """
                INSERT INTO analysis (
                    test_request_id, sample_id, attempt_number, analysis_type
                )
                VALUES (?, ?, 2, 'repeat')
                """,
                (current_order["test_request_id"], current_order["sample_id"]),
            )
