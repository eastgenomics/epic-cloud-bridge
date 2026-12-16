"""Errors raised by the results database."""


class OrderNotFound(LookupError):
    """No current order matches a re-identification lookup."""


class AmbiguousOrder(LookupError):
    """More than one current order matches a re-identification lookup."""


class PatientMismatch(ValueError):
    """An order names a specimen or test already held for another patient."""


class SchemaVersionMismatch(RuntimeError):
    """The database file was created by a different schema version."""
