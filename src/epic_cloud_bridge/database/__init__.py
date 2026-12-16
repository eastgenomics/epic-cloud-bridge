"""HL7 results database (SQLite, on-prem, holds patient identifiers).

Layout:
  schema.sql            tables, indexes and history-protection triggers
  connection.py         open_database(), schema creation and version check
  errors.py             exceptions raised by this package
  incoming_messages.py  messages received from the TIE
  orders.py             patient, sample, test request from an order
  analyses.py           repeats, reanalysis, sequencing run
  reidentification.py   single-hit lookup from result back to patient
  outgoing_messages.py  messages sent to the TIE

Every function takes an open connection as its first argument:

    from epic_cloud_bridge.database import open_database
    from epic_cloud_bridge.database.incoming_messages import (
        record_incoming_message,
    )
    from epic_cloud_bridge.database.orders import register_order

    with open_database("results.sqlite") as connection:
        incoming_message = record_incoming_message(connection, raw_message)
        register_order(connection, incoming_message["incoming_message_id"])
"""

from .connection import SCHEMA_VERSION, open_database
from .errors import (
    AmbiguousOrder,
    OrderNotFound,
    PatientMismatch,
    SchemaVersionMismatch,
)

__all__ = [
    "SCHEMA_VERSION",
    "open_database",
    "AmbiguousOrder",
    "OrderNotFound",
    "PatientMismatch",
    "SchemaVersionMismatch",
]
