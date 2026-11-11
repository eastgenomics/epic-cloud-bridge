import pytest

from epic_cloud_bridge.pseudonymiser import EgressRejected, egress_guard


def test_guard_rejects_keys_not_on_allowlist():
    with pytest.raises(EgressRejected):
        egress_guard({"schema_version": 1, "surname": "x"}, [])


def test_guard_catches_identifier_hidden_in_another_field():
    outbound_payload = {
        "schema_version": 1,
        "specimen_id": "SP-26278R0001",
        "test_code": "R134.1",
        # MRN smuggled into a loosely validated field
        "received_at": "3124461",
    }
    with pytest.raises(EgressRejected):
        egress_guard(outbound_payload, ["3124461"])


def test_guard_rejects_malformed_test_code():
    outbound_payload = {
        "schema_version": 1,
        "specimen_id": "SP-26278R0001",
        "test_code": "LAB9620",
        "received_at": "2026-10-05T10:20:00+00:00",
    }
    with pytest.raises(EgressRejected):
        egress_guard(outbound_payload, [])
