-- HL7 results database (on-prem, holds patient identifiers).
--
-- SQLite version of the "HL7 Results Schema" ER diagram, plus run_id on
-- analysis (the sequencing run / instrument ID: sample + run is the
-- unique key the architecture asks for).
--
-- Translation from the PostgreSQL design:
--   bigint      -> INTEGER
--   timestamptz -> TEXT, ISO-8601 in UTC
--   jsonb       -> TEXT checked with json_valid() (no GIN index in SQLite)
--   boolean     -> INTEGER 0/1
--
-- Where the real Epic order differs from the field the diagram names:
--   specimen number   ORC-4 (no SPM segment in the order)
--   filler order no.  OBR-3 (ORC-3 is empty)
--   specimen type     ZSP-3 (custom Epic segment, no SPM-4)
--   test code         R-code from the "Variant Interface Information" NTE
--                     (e.g. R134.1), not OBR-4, which is Beaker's
--                     procedure code and is not stored
--   NHS number        not in PID yet, so nullable; patients are matched
--                     by MRN through patient_identifier
--
-- The schema version is set by connection.py after this script runs.


-- One row per person, keyed on NHS number where known.
CREATE TABLE patient (
    patient_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    nhs_number           TEXT UNIQUE,
    family_name          TEXT,
    given_name           TEXT,
    date_of_birth        TEXT,
    sex                  TEXT
);


-- MRNs and other PID-3 identifiers from each trust.
CREATE TABLE patient_identifier (
    patient_id           INTEGER NOT NULL REFERENCES patient (patient_id),
    identifier           TEXT NOT NULL,
    assigning_authority  TEXT NOT NULL,
    identifier_type      TEXT NOT NULL,
    PRIMARY KEY (identifier, assigning_authority, identifier_type)
);


-- Every HL7 message received, raw, with parsed MSH fields, processing
-- status and the ACK sent back.
CREATE TABLE incoming_message (
    incoming_message_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at          TEXT NOT NULL,
    raw_message          TEXT NOT NULL,
    parsed_json          TEXT CHECK (
                             parsed_json IS NULL OR json_valid(parsed_json)
                         ),
    parser_version       TEXT,
    parsed_at            TEXT,
    message_hash         TEXT NOT NULL,
    sending_application  TEXT,                               -- MSH-3
    sending_facility     TEXT,                               -- MSH-4
    message_type         TEXT,                               -- MSH-9
    control_id           TEXT,                               -- MSH-10
    duplicate_of_id      INTEGER
                         REFERENCES incoming_message (incoming_message_id),
    status               TEXT NOT NULL DEFAULT 'received' CHECK (
                             status IN (
                                 'received', 'processed',
                                 'duplicate', 'rejected'
                             )
                         ),
    ack_code             TEXT CHECK (
                             ack_code IS NULL
                             OR ack_code IN ('AA', 'AE', 'AR')
                         )
);


-- Physical specimens and derived samples such as extracted DNA.
CREATE TABLE sample (
    sample_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id           INTEGER NOT NULL REFERENCES patient (patient_id),
    specimen_number      TEXT NOT NULL UNIQUE,               -- ORC-4
    specimen_type        TEXT,                               -- ZSP-3
    collected_at         TEXT,
    received_at          TEXT,
    parent_sample_id     INTEGER REFERENCES sample (sample_id),
    created_from_message_id INTEGER
                         REFERENCES incoming_message (incoming_message_id)
);


-- The order: placer and filler numbers and the requested test.
CREATE TABLE test_request (
    test_request_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id           INTEGER NOT NULL REFERENCES patient (patient_id),
    placer_order_number  TEXT,                               -- ORC-2
    filler_order_number  TEXT NOT NULL UNIQUE,               -- OBR-3
    test_code            TEXT NOT NULL,      -- R-code from NTE, e.g. R134.1
    status               TEXT NOT NULL DEFAULT 'ordered',
    reanalysis_of_id     INTEGER REFERENCES test_request (test_request_id),
    created_from_message_id INTEGER
                         REFERENCES incoming_message (incoming_message_id)
);


-- Each attempt at a test. Only one per request has is_current set.
CREATE TABLE analysis (
    analysis_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    test_request_id      INTEGER NOT NULL
                         REFERENCES test_request (test_request_id),
    sample_id            INTEGER NOT NULL REFERENCES sample (sample_id),
    run_id               TEXT,           -- sequencing run / instrument ID
    attempt_number       INTEGER NOT NULL,
    analysis_type        TEXT NOT NULL CHECK (
                             analysis_type IN (
                                 'initial', 'repeat', 'reanalysis'
                             )
                         ),
    reason               TEXT,
    supersedes_id        INTEGER REFERENCES analysis (analysis_id),
    pipeline_version     TEXT,
    status               TEXT NOT NULL DEFAULT 'pending',
    is_current           INTEGER NOT NULL DEFAULT 1
                         CHECK (is_current IN (0, 1)),
    UNIQUE (test_request_id, attempt_number)
);

CREATE UNIQUE INDEX one_current_analysis_per_test_request
    ON analysis (test_request_id) WHERE is_current = 1;


-- Results and order responses sent, as JSON and as the serialised HL7,
-- with delivery attempts and the ACK received.
CREATE TABLE outgoing_message (
    outgoing_message_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    control_id           TEXT NOT NULL UNIQUE,               -- MSH-10
    message_type         TEXT NOT NULL,                      -- e.g. ORU^R01
    test_request_id      INTEGER REFERENCES test_request (test_request_id),
    analysis_id          INTEGER REFERENCES analysis (analysis_id),
    in_response_to_id    INTEGER
                         REFERENCES incoming_message (incoming_message_id),
    result_status        TEXT CHECK (                        -- OBR-25
                             result_status IS NULL
                             OR result_status IN ('P', 'F', 'C', 'X')
                         ),
    supersedes_id        INTEGER
                         REFERENCES outgoing_message (outgoing_message_id),
    raw_message          TEXT NOT NULL,
    message_json         TEXT CHECK (
                             message_json IS NULL OR json_valid(message_json)
                         ),
    status               TEXT NOT NULL DEFAULT 'pending' CHECK (
                             status IN ('pending', 'sent', 'failed')
                         ),
    attempts             INTEGER NOT NULL DEFAULT 0,
    ack_code             TEXT                                -- MSA-1
);


-- Lookups used for duplicate detection and re-identification.
CREATE INDEX incoming_message_by_sender_and_control_id
    ON incoming_message (sending_application, control_id);

CREATE INDEX incoming_message_by_hash
    ON incoming_message (message_hash);

CREATE INDEX analysis_by_sample
    ON analysis (sample_id);


-- History protection for the message tables (the audit trail): rows are
-- never deleted and what was received or sent never changes. Processing
-- fields (status, ack_code, parsed_json, attempts) may change.
CREATE TRIGGER incoming_message_no_delete
BEFORE DELETE ON incoming_message
BEGIN
    SELECT RAISE(ABORT, 'incoming_message is append-only');
END;

CREATE TRIGGER incoming_message_content_cannot_change
BEFORE UPDATE OF
    incoming_message_id, received_at, raw_message, message_hash,
    sending_application, sending_facility, message_type, control_id
ON incoming_message
BEGIN
    SELECT RAISE(ABORT, 'received message content cannot be changed');
END;

CREATE TRIGGER outgoing_message_no_delete
BEFORE DELETE ON outgoing_message
BEGIN
    SELECT RAISE(ABORT, 'outgoing_message is append-only');
END;

CREATE TRIGGER outgoing_message_content_cannot_change
BEFORE UPDATE OF
    outgoing_message_id, control_id, message_type, raw_message,
    message_json, test_request_id, analysis_id, in_response_to_id,
    result_status, supersedes_id
ON outgoing_message
BEGIN
    SELECT RAISE(ABORT, 'sent message content cannot be changed');
END;
