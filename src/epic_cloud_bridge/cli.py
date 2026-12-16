"""Command line for the Trust-side components.

    epic-cloud-bridge init-db       DATABASE
    epic-cloud-bridge receive-order DATABASE ORDER_FILE
    epic-cloud-bridge deanonymise   DATABASE RESULT_FILE [--output ORU_FILE]

Each command does what the matching README snippet does, so the
components can be tried without writing Python. Use "-" as the file to
read from standard input.

Nothing printed here holds PID: receive-order prints only the outbound
JSON (already checked by the egress guard), and deanonymise prints row
IDs and status. The ORU^R01 itself does hold PID, so it is written only
to the file named with --output, which must stay on Trust storage.

Exit codes: 0 done, 1 the message or result was refused, 2 bad usage
(e.g. the database file does not exist).
"""

import argparse
import json
import sys
from pathlib import Path

from .database import (
    AmbiguousOrder,
    OrderNotFound,
    PatientMismatch,
    SchemaVersionMismatch,
    open_database,
)
from .database.incoming_messages import (
    record_incoming_message,
    set_incoming_message_outcome,
)
from .database.orders import register_order
from .deanonymiser import (
    InvalidResult,
    ResultAlreadySent,
    ResultOrderMismatch,
    RunMismatch,
    deanonymise,
)
from .pseudonymiser import EgressRejected, UnsupportedMessage, pseudonymise

EXIT_REFUSED = 1
EXIT_USAGE = 2

# Errors whose messages are written not to echo values from a message,
# so they are safe to print.
REFUSAL_ERRORS = (
    UnsupportedMessage,
    EgressRejected,
    PatientMismatch,
    InvalidResult,
    OrderNotFound,
    AmbiguousOrder,
    RunMismatch,
    ResultAlreadySent,
    ResultOrderMismatch,
    SchemaVersionMismatch,
)


class UsageError(Exception):
    """The command was called wrongly; nothing was done."""


def read_input(file_argument: str) -> str:
    if file_argument == "-":
        return sys.stdin.read()
    input_path = Path(file_argument)
    if not input_path.is_file():
        raise UsageError(f"no such file: {input_path}")
    # newline="" keeps the HL7 segment separator (\r) as it is
    with input_path.open(newline="") as input_file:
        return input_file.read()


def existing_database(database_argument: str) -> Path:
    """Refuse a missing file: a typo would otherwise make a new database."""
    database_path = Path(database_argument)
    if not database_path.is_file():
        raise UsageError(
            f"no database at {database_path}; create it with "
            f"'epic-cloud-bridge init-db {database_path}'"
        )
    return database_path


def init_db(arguments: argparse.Namespace) -> None:
    database_path = Path(arguments.database)
    already_existed = database_path.exists()
    with open_database(database_path):
        pass
    state = "checked" if already_existed else "created"
    print(f"{state} {database_path}", file=sys.stderr)


def receive_order(arguments: argparse.Namespace) -> None:
    """Store an order, pseudonymise it and register it.

    Prints the outbound JSON (what may be sent to AWS), or nothing for a
    resend of an order already received.
    """
    database_path = existing_database(arguments.database)
    raw_order_message = read_input(arguments.order_file)

    with open_database(database_path) as connection:
        incoming_message = record_incoming_message(
            connection, raw_order_message
        )
        incoming_message_id = incoming_message["incoming_message_id"]

        if incoming_message["status"] == "duplicate":
            set_incoming_message_outcome(
                connection, incoming_message_id, "duplicate", "AA"
            )
            print(
                f"incoming message {incoming_message_id}: duplicate of "
                f"{incoming_message['duplicate_of_id']}, nothing to send",
                file=sys.stderr,
            )
            return

        try:
            outbound_json, _ = pseudonymise(raw_order_message)
            register_order(connection, incoming_message_id)
        except REFUSAL_ERRORS:
            set_incoming_message_outcome(
                connection, incoming_message_id, "rejected", "AR"
            )
            raise
        set_incoming_message_outcome(
            connection, incoming_message_id, "processed", "AA"
        )

    print(f"incoming message {incoming_message_id}: processed", file=sys.stderr)
    print(outbound_json)


def deanonymise_result(arguments: argparse.Namespace) -> None:
    """Turn a released result into a pending ORU^R01 for Epic."""
    database_path = existing_database(arguments.database)
    result_json = read_input(arguments.result_file)

    output_path = Path(arguments.output) if arguments.output else None
    if output_path is not None and output_path.exists():
        raise UsageError(f"{output_path} already exists; not overwriting")

    with open_database(database_path) as connection:
        outgoing_message = deanonymise(connection, result_json)

    if output_path is not None:
        with output_path.open("x", newline="") as output_file:
            output_file.write(outgoing_message["raw_message"])

    print(
        json.dumps(
            {
                "outgoing_message_id": outgoing_message["outgoing_message_id"],
                "control_id": outgoing_message["control_id"],
                "status": outgoing_message["status"],
                "written_to": str(output_path) if output_path else None,
            }
        )
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="epic-cloud-bridge",
        description="Epic Cloud Bridge, Trust-side components.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    # every command works on the results database, given first
    database_parser = argparse.ArgumentParser(add_help=False)
    database_parser.add_argument(
        "database", help="results database file (holds PID: Trust storage only)"
    )

    init_db_parser = commands.add_parser(
        "init-db",
        parents=[database_parser],
        help="create the results database, or check an existing one",
    )
    init_db_parser.set_defaults(handler=init_db)

    receive_parser = commands.add_parser(
        "receive-order",
        parents=[database_parser],
        help="store, pseudonymise and register an Epic order; "
        "prints the outbound JSON",
    )
    receive_parser.add_argument(
        "order_file", help="HL7 order message, or - for standard input"
    )
    receive_parser.set_defaults(handler=receive_order)

    deanonymise_parser = commands.add_parser(
        "deanonymise",
        parents=[database_parser],
        help="turn a released result JSON into a pending ORU^R01",
    )
    deanonymise_parser.add_argument(
        "result_file", help="result JSON, or - for standard input"
    )
    deanonymise_parser.add_argument(
        "--output",
        help="write the ORU^R01 here (holds PID: Trust storage only)",
    )
    deanonymise_parser.set_defaults(handler=deanonymise_result)

    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        arguments.handler(arguments)
    except UsageError as usage_error:
        print(f"epic-cloud-bridge: {usage_error}", file=sys.stderr)
        return EXIT_USAGE
    except REFUSAL_ERRORS as refusal:
        print(
            f"epic-cloud-bridge: refused ({type(refusal).__name__}): {refusal}",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    return 0

if __name__ == "__main__":
    sys.exit(main())
