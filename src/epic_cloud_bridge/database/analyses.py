"""Analysis attempts: repeats, reanalysis and the sequencing run used.

Only one analysis per test request is current (enforced by a unique
index in schema.sql). Starting a new one marks the old one as not
current and points back to it through supersedes_id.
"""

import logging
import sqlite3

from .connection import fetch_one
from .errors import OrderNotFound

logger = logging.getLogger(__name__)


def start_new_analysis(
    connection: sqlite3.Connection,
    test_request_id: int,
    analysis_type: str,
    reason: str,
    sample_id: int | None = None,
    run_id: str | None = None,
    pipeline_version: str | None = None,
) -> int:
    """Add a repeat or reanalysis that supersedes the current analysis.

    Uses the current analysis's sample unless sample_id is given (e.g. a
    re-extraction). Returns the new analysis_id.
    """
    with connection:
        current_analysis = fetch_one(
            connection,
            """
            SELECT * FROM analysis
            WHERE test_request_id = ? AND is_current = 1
            """,
            (test_request_id,),
        )
        if current_analysis is None:
            raise OrderNotFound(
                f"no current analysis for test request {test_request_id}"
            )

        connection.execute(
            "UPDATE analysis SET is_current = 0 WHERE analysis_id = ?",
            (current_analysis["analysis_id"],),
        )
        new_analysis_id = connection.execute(
            """
            INSERT INTO analysis (
                test_request_id, sample_id, run_id, attempt_number,
                analysis_type, reason, supersedes_id, pipeline_version
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                test_request_id,
                sample_id or current_analysis["sample_id"],
                run_id,
                current_analysis["attempt_number"] + 1,
                analysis_type,
                reason,
                current_analysis["analysis_id"],
                pipeline_version,
            ),
        ).lastrowid
    logger.info(
        "analysis %d (%s) supersedes analysis %d for test request %d",
        new_analysis_id,
        analysis_type,
        current_analysis["analysis_id"],
        test_request_id,
    )
    return new_analysis_id


def set_analysis_run(
    connection: sqlite3.Connection,
    analysis_id: int,
    run_id: str,
    pipeline_version: str | None = None,
) -> None:
    """Record which sequencing run (instrument ID) an analysis used."""
    with connection:
        connection.execute(
            """
            UPDATE analysis
            SET run_id = ?,
                pipeline_version = COALESCE(?, pipeline_version)
            WHERE analysis_id = ?
            """,
            (run_id, pipeline_version, analysis_id),
        )
    logger.info("analysis %d: run_id=%s", analysis_id, run_id)
