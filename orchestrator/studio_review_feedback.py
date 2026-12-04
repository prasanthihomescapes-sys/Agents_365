"""Private, non-authorizing change requests for one exact Studio candidate."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing

from core import encode, fingerprint
from studio_builder_handoff import private_jobs
from studio_candidate_preview import inspect_record

DB_NAME = "review-feedback.sqlite"
MAX_NOTE = 1200
SCHEMA = """
CREATE TABLE IF NOT EXISTS change_requests (
    digest TEXT PRIMARY KEY,
    scope_sha256 TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS change_requests_no_update
BEFORE UPDATE ON change_requests BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
CREATE TRIGGER IF NOT EXISTS change_requests_no_delete
BEFORE DELETE ON change_requests BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
"""


def target(ready, record, packet):
    inspected = inspect_record(record, packet)
    if (record["work_order"] != ready["order_envelope"]["work_order"]
            or record["receipt"]["contract_sha256"] != ready["contract_pin"]):
        raise ValueError("Feedback does not match the approved candidate.")
    return {
        "candidate_sha256": inspected["candidate_sha256"],
        "receipt_sha256": record["receipt_sha256"],
        "work_order_sha256": record["work_order_sha256"],
        "packet_sha256": record["work_order"]["packet_sha256"],
    }


def journal(ready):
    root = private_jobs(ready["jobs"], Path(ready["repo"]).resolve())
    path = root / DB_NAME
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Invalid private feedback store.")
    return path


def save_feedback(ready, record, packet, text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_NOTE or "\0" in text:
        raise ValueError("Enter a short revision note.")
    binding = target(ready, record, packet)
    body = {"kind": "changes_requested", "binding": binding, "note": text.strip(),
            "execution_authorized": False, "release_authorized": False}
    ident = fingerprint(body)
    with closing(sqlite3.connect(journal(ready), timeout=5)) as db:
        db.executescript(SCHEMA)
        with db:
            row = db.execute("INSERT INTO change_requests VALUES(?,?,?) ON CONFLICT(digest) DO NOTHING",
                             (ident, fingerprint(binding), encode(body)))
            saved = row.rowcount == 1
            current = db.execute("SELECT scope_sha256,body FROM change_requests WHERE digest=?", (ident,)).fetchone()
            if current != (fingerprint(binding), encode(body)):
                raise ValueError("Feedback receipt mismatch.")
    return saved


def read_feedback(ready, record, packet):
    """Read only matching notes; a first view creates no file."""
    path = Path(ready["jobs"]).resolve() / DB_NAME
    if not path.exists() and not path.is_symlink():
        return []
    binding = target(ready, record, packet)
    pin = fingerprint(binding)
    path = journal(ready)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        results = db.execute("SELECT digest,body FROM change_requests WHERE scope_sha256=? ORDER BY rowid DESC LIMIT 50",
                             (pin,)).fetchall()
    notes = []
    for digest, raw in results:
        body = json.loads(raw)
        if (not isinstance(body, dict) or set(body) != {"kind", "binding", "note", "execution_authorized",
                                                       "release_authorized"}
                or fingerprint(body) != digest or body["binding"] != binding
                or body["kind"] != "changes_requested" or body["execution_authorized"] is not False
                or body["release_authorized"] is not False or not isinstance(body["note"], str)):
            raise ValueError("Stored feedback does not match the current candidate.")
        notes.append(body["note"])
    return notes
