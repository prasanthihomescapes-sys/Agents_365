"""Export expressly selected meeting actions as an inert, draft-only CSV."""
import csv
from io import StringIO
import re
import unicodedata

COLUMNS = ("action_id", "owner", "due_date", "action", "tenant_id", "meeting_id",
           "source_lines", "input_sha256", "status")


def text_cell(value):
    if type(value) is not str or not value.isprintable():
        raise ValueError("CSV fields must be single-line text.")
    prefix = unicodedata.normalize("NFKC", value).lstrip()
    return "'" + value if prefix.startswith(("=", "+", "-", "@")) else value


def draft_csv(report, selected):
    if (report.get("status") != "ready_for_human_review"
            or report.get("human_review_required") is not True
            or report.get("execution_authorized") is not False
            or report.get("release_authorized") is not False):
        raise ValueError("Select actions from a reviewable draft only.")
    if (type(selected) not in (list, tuple) or not selected
            or any(type(i) is not str for i in selected) or len(set(selected)) != len(selected)):
        raise ValueError("Select one or more distinct actions.")
    actions = report["draft"]
    ids = [action["id"] for action in actions]
    if len(set(ids)) != len(ids) or not set(selected) <= set(ids):
        raise ValueError("Selected actions must belong to this exact draft.")
    pin = report["input_sha256"]
    if type(pin) is not str or not re.fullmatch("[0-9a-f]{64}", pin):
        raise ValueError("Missing input provenance.")
    scope = report["scope"]
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    wanted = set(selected)
    for row in actions:
        if row["id"] not in wanted:
            continue
        refs = [ref["line"] for ref in row["sources"]]
        if not refs or any(type(n) is not int or n < 1 for n in refs):
            raise ValueError("Missing source line provenance.")
        writer.writerow(tuple(text_cell(value) for value in (
            row["id"], row["owner"], row["due"], row["task"], scope["tenant"], scope["meeting"],
            ";".join(map(str, refs)), pin, "draft_human_review_required")))
    return buffer.getvalue().encode("utf-8")
