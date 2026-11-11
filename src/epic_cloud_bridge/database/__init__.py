"""HL7 results database (SQLite, on-prem, holds patient identifiers).

Layout:
  schema.sql            tables, indexes and history-protection triggers
  connection.py         open_database(), schema creation and version check
  errors.py             exceptions raised by this package

Open the database with:

    from epic_cloud_bridge.database import open_database

    with open_database("results.sqlite") as connection:
        ...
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
