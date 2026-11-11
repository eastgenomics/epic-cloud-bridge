"""Errors raised by the pseudonymiser."""


class UnsupportedMessage(Exception):
    """The order is not one the pseudonymiser handles, e.g. a cancellation."""


class EgressRejected(Exception):
    """The outbound JSON failed the egress guard and must not leave."""
