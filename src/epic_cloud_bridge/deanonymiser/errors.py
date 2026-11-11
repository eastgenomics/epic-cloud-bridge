"""Errors raised by the deanonymiser."""


class InvalidResult(Exception):
    """The result JSON from the cloud failed validation."""


class ResultOrderMismatch(Exception):
    """The order given to the composer is not the order the result is for."""
