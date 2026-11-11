"""Deanonymiser: from a released cloud result back to Epic.

Layout:
  result_input.py    read and validate the result JSON from the cloud
  errors.py          exceptions raised by this package
"""

from .errors import (
    InvalidResult,
)

__all__ = [
    "InvalidResult",
]
