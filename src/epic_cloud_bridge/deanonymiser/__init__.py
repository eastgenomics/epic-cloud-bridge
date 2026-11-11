"""Deanonymiser: from a released cloud result back to Epic.

Layout:
  result_input.py    read and validate the result JSON from the cloud
  result_message.py  compose the ORU^R01 from the original Epic order
  deanonymise.py     re-identify, compose and record the result message
  errors.py          exceptions raised by this package

Usage:

    from epic_cloud_bridge.database import open_database
    from epic_cloud_bridge.deanonymiser import deanonymise

    with open_database("results.sqlite") as connection:
        outgoing_message = deanonymise(connection, result_json)
"""

from .deanonymise import deanonymise
from .errors import (
    InvalidResult,
    ResultAlreadySent,
    ResultOrderMismatch,
    RunMismatch,
)

__all__ = [
    "deanonymise",
    "InvalidResult",
    "ResultAlreadySent",
    "ResultOrderMismatch",
    "RunMismatch",
]
