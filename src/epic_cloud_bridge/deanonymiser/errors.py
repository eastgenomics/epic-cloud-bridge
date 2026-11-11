"""Errors raised by the deanonymiser."""


class InvalidResult(Exception):
    """The result JSON from the cloud failed validation."""


class ResultOrderMismatch(Exception):
    """The order given to the composer is not the order the result is for."""


class RunMismatch(Exception):
    """The result is from a different sequencing run than the analysis."""


class ResultAlreadySent(Exception):
    """The analysis already has a different result recorded."""
