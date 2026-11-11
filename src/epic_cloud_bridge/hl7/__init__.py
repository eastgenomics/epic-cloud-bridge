"""HL7 v2 reading shared by the pseudonymiser, database and deanonymiser.

Layout:
  parser.py         split a message into segments and fields, unescape
  order_details.py  the fields of an Epic order, by HL7 position

Only this package knows HL7 field positions in Epic orders.
"""

from .parser import HL7ParseError, Message, parse

__all__ = ["HL7ParseError", "Message", "parse"]
