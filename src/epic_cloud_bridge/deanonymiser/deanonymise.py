"""Deanonymiser: from a released cloud result to the ORU^R01 for Epic.

    result JSON from the egress queue
      -> validate                      (result_input: fails closed)
      -> re-identify                   (single-hit lookup on specimen + test)
      -> check the sequencing run      (must match the run on the analysis)
      -> compose ORU^R01               (patient segments copied from the order)
      -> record it as pending          (outgoing_message, before any send)

Sending over MLLP and handling the ACK happen afterwards, from the
pending row.

Safe to repeat: the egress queue may deliver the same result twice. A
redelivery returns the message already recorded instead of making a
second one. A different result for an analysis that already has one is
refused, because amended results (status C) are not supported yet.
"""

import json
import logging
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone

from ..database.analyses import set_analysis_run
from ..database.incoming_messages import get_incoming_message
from ..database.outgoing_messages import (
    find_result_messages_for_analysis,
    get_outgoing_message,
    record_outgoing_message,
)
from ..database.reidentification import find_current_order
from .errors import ResultAlreadySent, RunMismatch
from .result_input import CloudResult, read_cloud_result
from .result_message import (
    RESULT_MESSAGE_TYPE,
    compose_result_message,
    new_control_id,
)

logger = logging.getLogger(__name__)


def find_redelivered_result(
    connection: sqlite3.Connection,
    analysis_id: int,
    cloud_result: CloudResult,
) -> dict | None:
    """The message already recorded for this exact result, if any.

    Raises ResultAlreadySent if the analysis has a result message for
    different content.
    """
    existing_result_messages = find_result_messages_for_analysis(
        connection, analysis_id
    )
    for existing_result_message in existing_result_messages:
        if json.loads(existing_result_message["message_json"]) == asdict(
            cloud_result
        ):
            return existing_result_message
    if existing_result_messages:
        raise ResultAlreadySent(
            f"analysis {analysis_id} already has a different result"
        )
    return None


def deanonymise(
    connection: sqlite3.Connection,
    result_json: str,
    composed_at: datetime | None = None,
) -> dict:
    """Turn a cloud result into a pending ORU^R01; returns its row."""
    cloud_result = read_cloud_result(result_json)

    current_order = find_current_order(
        connection, cloud_result.specimen_id, cloud_result.test_code
    )
    analysis_id = current_order["analysis_id"]

    run_on_analysis = current_order["run_id"]
    if run_on_analysis is not None and run_on_analysis != cloud_result.run_id:
        raise RunMismatch(
            f"result is from another run than analysis {analysis_id}"
        )

    redelivered_result = find_redelivered_result(
        connection, analysis_id, cloud_result
    )
    if redelivered_result is not None:
        logger.info(
            "result redelivered for analysis %d: returning outgoing "
            "message %d",
            analysis_id,
            redelivered_result["outgoing_message_id"],
        )
        return redelivered_result

    order_message = get_incoming_message(
        connection, current_order["created_from_message_id"]
    )
    control_id = new_control_id()
    result_message_text = compose_result_message(
        order_message["raw_message"],
        cloud_result,
        control_id,
        composed_at or datetime.now(timezone.utc),
    )

    if run_on_analysis is None:
        # first result for this analysis: record the run it came from
        set_analysis_run(connection, analysis_id, cloud_result.run_id)

    outgoing_message_id = record_outgoing_message(
        connection,
        control_id=control_id,
        message_type=RESULT_MESSAGE_TYPE,
        raw_message=result_message_text,
        test_request_id=current_order["test_request_id"],
        analysis_id=analysis_id,
        in_response_to_id=order_message["incoming_message_id"],
        result_status=cloud_result.result_status,
        message_json=asdict(cloud_result),
    )
    return get_outgoing_message(connection, outgoing_message_id)
