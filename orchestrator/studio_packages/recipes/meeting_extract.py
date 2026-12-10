"""Read structured meeting notes as inert, line-addressed evidence."""
from datetime import date
import re

SKILL = "meeting-note-reader@1"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", re.ASCII)
FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)


def extract(notes):
    rows, unresolved = [], []
    for number, line in enumerate(notes.split("\n"), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        kind, *fields = parts
        reason = "unrecognized_line"
        if kind in {"ACTION", "AMEND"} and len(fields) == 4:
            item, owner, due, body = fields
            reason = "invalid_action_fields"
            if ID.fullmatch(item) and 0 < len(owner) <= 80 and 0 < len(body) <= 400 and FORMAT.fullmatch(due):
                try:
                    date.fromisoformat(due)
                except ValueError:
                    pass
                else:
                    rows.append({"kind": kind, "id": item, "owner": owner, "due": due, "task": body,
                                 "source": {"line": number, "quote": line}})
                    continue
        unresolved.append({"line": number, "reason": reason})
    return {"rows": rows, "unresolved": unresolved}
