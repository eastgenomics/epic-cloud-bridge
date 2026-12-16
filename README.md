# Epic Cloud Bridge – Trust-side components

The Epic Cloud Bridge sends genomic test orders from Epic to the cloud
for analysis, and brings the results back to Epic. Patient
identifiers (PID) never leave the Trust: only a pseudonymised specimen ID
and test code go out, and the patient is looked up again on-prem when the
result comes back.

This repository holds the components that run inside the Trust:

```
Epic order (ORM^O01, HL7 over MLLP from the TIE)
  │
  ├─ database      store the message; register patient, sample, test request
  ├─ pseudonymiser build the outbound JSON and check it holds no PID
  │                       │
  │              ─────────┼───────── Trust boundary ─────────
  │                       ▼
  │                 AWS / DNAnexus: sequencing and analysis
  │                       │
  │              ─────────┼──────────────────────────────────
  │                       ▼
  └─ deanonymiser  read the released result, look up the one matching
                   order, compose the ORU^R01 for Epic and record it
```

Design documents:

- [Architecture](https://claude.ai/artifact/8ApBecWtnZgpDP85izgWk5)
- [HL7 Results Schema](https://claude.ai/artifact/DHQfcJkHvzPqHzh1HHf5MJ)
  (ER diagram the database is built from; ask for access if it doesn't open)

## Status

| Component | State |
|---|---|
| HL7 parsing and Epic order fields | done |
| Pseudonymiser and egress guard | done |
| Results database (SQLite) | done |
| Deanonymiser: result JSON → ORU^R01 | done, final results (status F) only |
| MLLP listener for orders | not started |
| MLLP sender for results, ACK handling | not started |
| Egress queue poller (SQS) | not started |
| Configuration (TIE header values, hosts, paths) | not started; values are constants for now |
| Variant OBX segments, amended results (status C) | not started |

## Setup

Python 3.10 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
```

Install in editable mode (`-e`): `schema.sql` is not yet declared as
package data, so a regular install would leave it out.

The code uses only the standard library. pytest is the only development
dependency.

## The database

There is no separate step to create the database: `open_database(path)`
creates the file, tables, indexes and triggers the first time it opens a
path that doesn't exist, and checks the schema version every time after.

```python
from epic_cloud_bridge.database import open_database

with open_database("/path/to/results.sqlite") as connection:
    ...
```

- **It holds PID.** Keep the file on Trust storage only, readable by the
  gateway's service account alone, and never copy it into the repository.
- **Schema changes.** The schema version is stored in the file
  (`PRAGMA user_version`). A database made by another version, or a file
  that isn't an Epic Cloud Bridge database, is refused with
  `SchemaVersionMismatch` rather than changed. There are no migrations
  yet: in development, delete the file and let it be recreated; never do
  that in production.
- **Looking inside.** `sqlite3 /path/to/results.sqlite` then e.g.
  `.tables` or `SELECT status, ack_code FROM outgoing_message;`
  (the `sqlite3` tool is in the `sqlite3` package on Ubuntu).

## Running the tests

The tests read a sample Epic order from `order_message.txt` in the
repository root. **This file is not committed** because it is a real-format
Epic message with patient-like details. Get a copy from the team and put
it in the repository root; without it, test collection fails with
`FileNotFoundError: .../order_message.txt`.

```bash
pytest                          # everything
pytest tests/pseudonymiser      # one component
pytest tests/test_end_to_end.py # one order through every step
```

No database server is needed: each test gets a fresh SQLite file in a
temporary directory.

## Command line

Installing the package adds an `epic-cloud-bridge` command that runs
the steps below without writing Python:

```bash
# create the database, or check an existing one
epic-cloud-bridge init-db results.sqlite

# store, pseudonymise and register an order; prints the outbound JSON
epic-cloud-bridge receive-order results.sqlite order.hl7

# turn a released result into a pending ORU^R01
epic-cloud-bridge deanonymise results.sqlite result.json --output result.hl7
```

- `receive-order` and `deanonymise` refuse a database file that doesn't
  exist (run `init-db` first), so a typo can't create an empty one.
- Pass `-` instead of a file name to read from standard input.
- Nothing printed holds PID. The ORU^R01 does, so it is only written to
  the `--output` file, which is never overwritten and must stay on Trust
  storage.
- Exit code 0 is done, 1 means the order or result was refused (the
  reason is logged), 2 is a usage error.
- Progress and refusals are logged to stderr. `--log-file bridge.log`
  appends them to a file instead, and `--log-level DEBUG` (or
  `WARNING`, `ERROR`) changes how much is logged; the default is `INFO`.

### Logging

Every module logs to `logging.getLogger(__name__)`, under the
`epic_cloud_bridge` logger. The package sets no handlers itself: the
`epic-cloud-bridge` command sets them, and a future listener or poller
should do the same at start-up.

Log lines hold row IDs, control IDs, specimen IDs, test codes and run
IDs, and never names, MRNs, dates of birth or message text, so log
files need no more protection than the outbound JSON.

## Using the components

Every database function takes an open connection as its first argument
(see [The database](#the-database) for how the file is created).

### Receive an order

```python
from epic_cloud_bridge.database import open_database
from epic_cloud_bridge.database.incoming_messages import (
    record_incoming_message,
)
from epic_cloud_bridge.database.orders import register_order
from epic_cloud_bridge.pseudonymiser import pseudonymise

with open_database("results.sqlite") as connection:
    incoming_message = record_incoming_message(connection, raw_order_message)
    if incoming_message["status"] != "duplicate":
        outbound_json, _ = pseudonymise(raw_order_message)
        register_order(connection, incoming_message["incoming_message_id"])
        # outbound_json is what may be sent to AWS
```

`outbound_json` looks like this, and nothing else is allowed out:

```json
{"received_at": "2026-10-05T10:20:00+00:00", "schema_version": 1,
 "specimen_id": "SP-26278R0001", "test_code": "R134.1"}
```

### Turn a released result into a message for Epic

```python
from epic_cloud_bridge.database import open_database
from epic_cloud_bridge.deanonymiser import deanonymise

with open_database("results.sqlite") as connection:
    outgoing_message = deanonymise(connection, result_json)
    # outgoing_message["raw_message"] is the ORU^R01, status "pending"
```

The result JSON from the egress queue (format v1, still to be agreed with
the AWS output collector):

```json
{
  "schema_version": 1,
  "specimen_id": "SP-26278R0001",
  "test_code": "R134.1",
  "run_id": "260126_A01303_0697_AHJF7LDRX7",
  "result_status": "F",
  "result_summary": "Genetic diagnosis not identified",
  "result": "No pathogenic variants were detected in the panel.",
  "implications": "This result does not exclude a genetic diagnosis.",
  "test_methodology": "One OBX per line.\n\nBlank lines are kept."
}
```

Calling `deanonymise` twice with the same result returns the message
already recorded, so a redelivery from the queue is harmless.

## Repository layout

```
src/epic_cloud_bridge/
  cli.py           the epic-cloud-bridge command
  hl7/             parser.py         split messages, unescape values
                   order_details.py  Epic order fields by HL7 position
  pseudonymiser/   pseudonymise.py   accept an order, build outbound JSON
                   egress_guard.py   allowlist and PID check before egress
  database/        schema.sql        tables, indexes, history triggers
                   connection.py     open_database(), schema version check
                   incoming_messages.py, orders.py, analyses.py,
                   reidentification.py, outgoing_messages.py
  deanonymiser/    result_input.py   read and validate the result JSON
                   result_message.py compose the ORU^R01
                   deanonymise.py    look up, compose and record
tests/             mirrors src/epic_cloud_bridge/, plus test_end_to_end.py
```

Each package has an `errors.py` with the exceptions it raises.

### Where Epic puts things

| Field | HL7 position |
|---|---|
| MRN, assigning authority, identifier type | PID-3.1, PID-3.4, PID-3.5 |
| Specimen number (`SP-…`) | ORC-4 |
| Placer order number (Epic) | ORC-2 |
| Filler order number (Beaker) | OBR-3 |
| Test code (`R134.1`) | NTE labelled `Variant Interface Information` |
| Specimen type | ZSP-3 |

Only the `hl7` package knows these positions.

## Rules the code keeps

- **Fail closed.** Anything unexpected raises, and nothing is sent. The
  egress guard allows only listed keys with well-formed values, and
  checks that the JSON holds none of the patient's identifiers.
- **Exactly one match.** Re-identification returns one order or raises;
  there is no best-match logic.
- **History is kept.** Received and sent messages are stored verbatim and
  cannot be deleted or edited (enforced by triggers in `schema.sql`).
- **No PID in the repository.** Never commit sample messages or database
  files. `*.sqlite` is in `.gitignore`.

## Contributing

- Use explicit names (`patient_segment`, not `pid` or `seg`) so the code
  reads clearly to people new to HL7. Put the HL7 code in a comment.
- Add tests next to the module you change, under the matching `tests/`
  folder.
- Error messages and log lines must not echo values from a message:
  they may be PID. Log row IDs instead, with `%s` arguments rather than
  f-strings.
