"""Re-identification: from a pseudonymised result back to the patient.

This is the safety-critical lookup. It is strictly single-hit: exactly
one match passes, no match or several matches raise. There is no
best-match logic, by design.
"""

import logging
import sqlite3

from .errors import AmbiguousOrder, OrderNotFound

logger = logging.getLogger(__name__)

CURRENT_ORDER_QUERY = """
    SELECT
        patient.patient_id,
        patient.nhs_number,
        patient.family_name,
        patient.given_name,
        patient.date_of_birth,
        patient.sex,
        sample.sample_id,
        sample.specimen_number,
        test_request.test_request_id,
        test_request.placer_order_number,
        test_request.filler_order_number,
        test_request.test_code,
        test_request.created_from_message_id,
        analysis.analysis_id,
        analysis.run_id,
        analysis.attempt_number,
        analysis.analysis_type
    FROM analysis
    JOIN sample ON sample.sample_id = analysis.sample_id
    JOIN test_request
        ON test_request.test_request_id = analysis.test_request_id
    JOIN patient ON patient.patient_id = test_request.patient_id
    WHERE analysis.is_current = 1
      AND sample.specimen_number = ?
      AND test_request.test_code = ?
"""


def find_current_order(
    connection: sqlite3.Connection,
    specimen_number: str,
    test_code: str,
    run_id: str | None = None,
) -> dict:
    """Patient, sample, test request and current analysis for a result.

    Pass run_id to also require the current analysis to be on that
    sequencing run.
    """
    query = CURRENT_ORDER_QUERY
    parameters: tuple = (specimen_number, test_code)
    if run_id is not None:
        query += " AND analysis.run_id = ?"
        parameters += (run_id,)

    matching_rows = connection.execute(query, parameters).fetchall()

    if not matching_rows:
        raise OrderNotFound(
            f"no current order for specimen {specimen_number}, "
            f"test {test_code}"
        )
    if len(matching_rows) > 1:
        raise AmbiguousOrder(
            f"{len(matching_rows)} current orders for specimen "
            f"{specimen_number}, test {test_code}"
        )
    logger.debug(
        "specimen %s, test %s re-identified: analysis %d",
        specimen_number,
        test_code,
        matching_rows[0]["analysis_id"],
    )
    return dict(matching_rows[0])
