"""Registering orders: patient, sample, test request, initial analysis.

Orders are idempotent: a second order for the same specimen and filler
order number updates the existing rows instead of adding new ones. The
earlier message stays in incoming_message, so nothing is lost.
"""

import logging
import sqlite3

from ..hl7.order_details import OrderDetails, extract_order_details
from ..hl7.parser import parse
from .connection import fetch_one
from .errors import PatientMismatch
from .incoming_messages import get_incoming_message
from .reidentification import find_current_order

logger = logging.getLogger(__name__)


def register_order(
    connection: sqlite3.Connection, incoming_message_id: int
) -> dict:
    """Create or update everything an order describes, in one transaction.

    Raises PatientMismatch if the specimen or filler order number already
    belongs to a different patient; nothing is written in that case.
    Returns the current order (see reidentification.find_current_order).
    """
    incoming_message = get_incoming_message(connection, incoming_message_id)
    order_details = extract_order_details(
        parse(incoming_message["raw_message"])
    )

    with connection:
        patient_id = find_or_create_patient(connection, order_details)
        sample_id = find_or_create_sample(
            connection, order_details, patient_id, incoming_message
        )
        test_request_id = create_or_update_test_request(
            connection, order_details, patient_id, incoming_message_id
        )
        create_initial_analysis_if_missing(
            connection, test_request_id, sample_id
        )

    current_order = find_current_order(
        connection, order_details.specimen_number, order_details.test_code
    )
    logger.info(
        "order registered from incoming message %d: patient=%d sample=%d "
        "test_request=%d analysis=%d",
        incoming_message_id,
        current_order["patient_id"],
        current_order["sample_id"],
        current_order["test_request_id"],
        current_order["analysis_id"],
    )
    return current_order


def find_or_create_patient(
    connection: sqlite3.Connection, order_details: OrderDetails
) -> int:
    """Match the patient by MRN; the latest order wins for demographics."""
    existing_identifier = fetch_one(
        connection,
        """
        SELECT patient_id FROM patient_identifier
        WHERE identifier = ? AND assigning_authority = ?
          AND identifier_type = ?
        """,
        (
            order_details.medical_record_number,
            order_details.assigning_authority,
            order_details.identifier_type,
        ),
    )
    demographics = (
        order_details.family_name,
        order_details.given_name,
        order_details.date_of_birth,
        order_details.sex,
    )

    if existing_identifier:
        patient_id = existing_identifier["patient_id"]
        connection.execute(
            """
            UPDATE patient
            SET family_name = ?, given_name = ?, date_of_birth = ?, sex = ?
            WHERE patient_id = ?
            """,
            demographics + (patient_id,),
        )
        return patient_id

    patient_id = connection.execute(
        """
        INSERT INTO patient (family_name, given_name, date_of_birth, sex)
        VALUES (?, ?, ?, ?)
        """,
        demographics,
    ).lastrowid
    connection.execute(
        """
        INSERT INTO patient_identifier (
            patient_id, identifier, assigning_authority, identifier_type
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            patient_id,
            order_details.medical_record_number,
            order_details.assigning_authority,
            order_details.identifier_type,
        ),
    )
    return patient_id


def find_or_create_sample(
    connection: sqlite3.Connection,
    order_details: OrderDetails,
    patient_id: int,
    incoming_message: dict,
) -> int:
    existing_sample = fetch_one(
        connection,
        "SELECT sample_id, patient_id FROM sample WHERE specimen_number = ?",
        (order_details.specimen_number,),
    )
    if existing_sample:
        if existing_sample["patient_id"] != patient_id:
            raise PatientMismatch(
                f"specimen {order_details.specimen_number} already "
                "belongs to a different patient"
            )
        return existing_sample["sample_id"]

    return connection.execute(
        """
        INSERT INTO sample (
            patient_id, specimen_number, specimen_type, received_at,
            created_from_message_id
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            patient_id,
            order_details.specimen_number,
            order_details.specimen_type,
            incoming_message["received_at"],
            incoming_message["incoming_message_id"],
        ),
    ).lastrowid


def create_or_update_test_request(
    connection: sqlite3.Connection,
    order_details: OrderDetails,
    patient_id: int,
    incoming_message_id: int,
) -> int:
    existing_test_request = fetch_one(
        connection,
        """
        SELECT test_request_id, patient_id FROM test_request
        WHERE filler_order_number = ?
        """,
        (order_details.filler_order_number,),
    )
    if existing_test_request:
        if existing_test_request["patient_id"] != patient_id:
            raise PatientMismatch(
                f"filler order {order_details.filler_order_number} "
                "already belongs to a different patient"
            )
        # a second message for the same order overwrites its details
        connection.execute(
            """
            UPDATE test_request
            SET placer_order_number = ?, test_code = ?
            WHERE test_request_id = ?
            """,
            (
                order_details.placer_order_number,
                order_details.test_code,
                existing_test_request["test_request_id"],
            ),
        )
        return existing_test_request["test_request_id"]

    return connection.execute(
        """
        INSERT INTO test_request (
            patient_id, placer_order_number, filler_order_number,
            test_code, created_from_message_id
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            patient_id,
            order_details.placer_order_number,
            order_details.filler_order_number,
            order_details.test_code,
            incoming_message_id,
        ),
    ).lastrowid


def create_initial_analysis_if_missing(
    connection: sqlite3.Connection, test_request_id: int, sample_id: int
) -> None:
    existing_analysis = fetch_one(
        connection,
        "SELECT analysis_id FROM analysis WHERE test_request_id = ?",
        (test_request_id,),
    )
    if existing_analysis:
        return
    connection.execute(
        """
        INSERT INTO analysis (
            test_request_id, sample_id, attempt_number, analysis_type
        )
        VALUES (?, ?, 1, 'initial')
        """,
        (test_request_id, sample_id),
    )
