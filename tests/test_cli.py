"""The epic-cloud-bridge command line: the README snippets, run as commands."""

import json
import pathlib
import sqlite3

import pytest

from epic_cloud_bridge.cli import EXIT_REFUSED, EXIT_USAGE, main
from epic_cloud_bridge.database import open_database
from epic_cloud_bridge.hl7.parser import parse

ORDER_MESSAGE_PATH = pathlib.Path(__file__).parents[1] / "order_message.txt"
PATIENT_IDENTIFIERS = ("3124461", "NMD", "PENGUIN", "20260915")
RESULT_FROM_CLOUD = {
    "schema_version": 1,
    "specimen_id": "SP-26278R0001",
    "test_code": "R134.1",
    "run_id": "260126_A01303_0697_AHJF7LDRX7",
    "result_status": "F",
    "result_summary": "Genetic diagnosis not identified",
    "result": "No pathogenic variants were detected.",
    "implications": "This result does not exclude a genetic diagnosis.",
    "test_methodology": "Targeted sequencing by NGS.",
}


@pytest.fixture
def database_path(tmp_path):
    path = tmp_path / "results.sqlite"
    assert main(["init-db", str(path)]) == 0
    return path


@pytest.fixture
def order_file():
    # not committed: it holds patient-like details (see README)
    if not ORDER_MESSAGE_PATH.is_file():
        pytest.skip("order_message.txt not in the repository root")
    return ORDER_MESSAGE_PATH


def write_result(tmp_path, **changed_values) -> pathlib.Path:
    result_path = tmp_path / "result.json"
    result_path.write_text(json.dumps({**RESULT_FROM_CLOUD, **changed_values}))
    return result_path


def test_init_db_creates_then_checks(tmp_path, capsys):
    database_path = tmp_path / "results.sqlite"

    assert main(["init-db", str(database_path)]) == 0
    assert main(["init-db", str(database_path)]) == 0

    assert database_path.is_file()
    logged = capsys.readouterr().err
    assert "database created" in logged
    assert "database checked" in logged


def test_init_db_refuses_a_file_that_is_not_an_epic_cloud_bridge_database(
    tmp_path, capsys
):
    other_database_path = tmp_path / "other.sqlite"
    with sqlite3.connect(other_database_path) as other_connection:
        other_connection.execute("CREATE TABLE something_else (x)")
    other_connection.close()

    assert main(["init-db", str(other_database_path)]) == EXIT_REFUSED
    assert "SchemaVersionMismatch" in capsys.readouterr().err


def test_commands_refuse_a_missing_database(tmp_path, capsys):
    missing_database_path = tmp_path / "typo.sqlite"
    result_path = write_result(tmp_path)

    exit_code = main(
        ["deanonymise", str(missing_database_path), str(result_path)]
    )

    assert exit_code == EXIT_USAGE
    assert not missing_database_path.exists()  # not created by accident
    assert "init-db" in capsys.readouterr().err


def test_invalid_result_is_refused(database_path, tmp_path, capsys):
    result_path = write_result(tmp_path, result_status="C")

    exit_code = main(["deanonymise", str(database_path), str(result_path)])

    assert exit_code == EXIT_REFUSED
    assert "InvalidResult" in capsys.readouterr().err


def test_result_for_unknown_order_is_refused(database_path, tmp_path, capsys):
    result_path = write_result(tmp_path)

    exit_code = main(["deanonymise", str(database_path), str(result_path)])

    assert exit_code == EXIT_REFUSED
    assert "OrderNotFound" in capsys.readouterr().err


def test_order_then_result_round_trip(
    database_path, order_file, tmp_path, capsys
):
    log_options = ["--log-level", "DEBUG"]
    assert (
        main(["receive-order", str(database_path), str(order_file)] + log_options)
        == 0
    )
    receive_log = capsys.readouterr()
    outbound_json = receive_log.out.strip()
    outbound_payload = json.loads(outbound_json)
    assert outbound_payload["specimen_id"] == "SP-26278R0001"
    for patient_identifier in PATIENT_IDENTIFIERS:
        assert patient_identifier not in outbound_json

    result_path = write_result(tmp_path)
    oru_path = tmp_path / "result.hl7"
    exit_code = main(
        [
            "deanonymise",
            str(database_path),
            str(result_path),
            "--output",
            str(oru_path),
        ]
        + log_options
    )

    assert exit_code == 0
    deanonymise_log = capsys.readouterr()
    printed = deanonymise_log.out
    logged = receive_log.err + deanonymise_log.err
    assert "order registered" in logged
    assert "outgoing message" in logged
    for patient_identifier in PATIENT_IDENTIFIERS:
        assert patient_identifier not in logged  # even at DEBUG
    for patient_identifier in PATIENT_IDENTIFIERS:
        assert patient_identifier not in printed  # PID only goes to the file
    summary = json.loads(printed)
    assert summary["status"] == "pending"

    with oru_path.open(newline="") as oru_file:
        result_message = parse(oru_file.read())
    patient_segment = result_message.single_segment("PID")
    assert result_message.get_value(patient_segment, 3, 1) == "3124461"


def test_resent_order_prints_nothing_to_send(
    database_path, order_file, capsys
):
    main(["receive-order", str(database_path), str(order_file)])
    capsys.readouterr()

    assert main(["receive-order", str(database_path), str(order_file)]) == 0

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "duplicate" in captured.err
    with open_database(database_path) as connection:
        statuses = [
            row["status"]
            for row in connection.execute(
                "SELECT status FROM incoming_message ORDER BY 1"
            )
        ]
    assert statuses == ["duplicate", "processed"]


def test_deanonymise_does_not_overwrite_output(
    database_path, tmp_path, capsys
):
    result_path = write_result(tmp_path)
    existing_path = tmp_path / "result.hl7"
    existing_path.write_text("keep me")

    exit_code = main(
        [
            "deanonymise",
            str(database_path),
            str(result_path),
            "--output",
            str(existing_path),
        ]
    )

    assert exit_code == EXIT_USAGE
    assert existing_path.read_text() == "keep me"


def test_refusal_is_logged_to_the_log_file(database_path, tmp_path, capsys):
    result_path = write_result(tmp_path)
    log_path = tmp_path / "bridge.log"

    exit_code = main(
        [
            "deanonymise",
            str(database_path),
            str(result_path),
            "--log-file",
            str(log_path),
        ]
    )

    assert exit_code == EXIT_REFUSED
    assert "ERROR epic_cloud_bridge.cli: refused (OrderNotFound)" in (
        log_path.read_text()
    )
    assert capsys.readouterr().err == ""  # the file replaces stderr


def test_log_level_hides_progress(tmp_path, capsys):
    database_path = tmp_path / "results.sqlite"

    assert main(["init-db", str(database_path), "--log-level", "WARNING"]) == 0

    assert capsys.readouterr().err == ""


def test_repeated_runs_do_not_log_twice(database_path, capsys):
    main(["init-db", str(database_path)])
    main(["init-db", str(database_path)])

    assert capsys.readouterr().err.count("database checked") == 2
