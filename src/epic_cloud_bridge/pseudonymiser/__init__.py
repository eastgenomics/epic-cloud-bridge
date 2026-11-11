"""Pseudonymiser: what of an Epic order may leave the Trust.

Layout:
  pseudonymise.py   accept an order and build the outbound JSON
  egress_guard.py   allowlist and identifier check on the outbound JSON
  errors.py         exceptions raised by this package

Usage:

    from epic_cloud_bridge.pseudonymiser import pseudonymise

    outbound_json, order_index_entry = pseudonymise(raw_message)
"""

from .egress_guard import egress_guard
from .errors import EgressRejected, UnsupportedMessage
from .pseudonymise import pseudonymise

__all__ = [
    "pseudonymise",
    "egress_guard",
    "EgressRejected",
    "UnsupportedMessage",
]
