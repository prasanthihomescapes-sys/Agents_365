"""Offline spreadsheet adapter; this module cannot open files or grant scope."""
import csv
from io import StringIO

ADAPTER = "campaign.csv@1"
HEADER = ("repository", "tenant", "campaign", "section", "source_id", "version", "value")


def decode(text, *, repo, scope, max_rows):
    """Normalize a bounded CSV snapshot without filtering mismatched rows."""
    records = []
    rows = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        if next(rows, None) != list(HEADER):
            raise ValueError("Unexpected campaign CSV header.")
        for row in rows:
            if len(row) != len(HEADER) or len(records) >= max_rows:
                raise ValueError("Unexpected campaign CSV row.")
            repository, tenant, campaign, section, source_id, version, value = row
            row_scope = {"tenant": tenant, "campaign": campaign}
            if repository != repo or row_scope != scope:
                raise ValueError("Campaign CSV row is outside the exported scope.")
            records.append({"scope": row_scope, "section": section, "source_id": source_id,
                            "version": version, "value": value})
    except csv.Error as exc:
        raise ValueError("Malformed campaign CSV.") from exc
    if not records:
        raise ValueError("Campaign CSV does not declare evidence scope.")
    return {"repository": repo, "scope": scope, "records": records}


def example(snapshot):
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(HEADER)
    for row in snapshot["records"]:
        writer.writerow([snapshot["repository"], row["scope"]["tenant"], row["scope"]["campaign"],
                         row["section"], row["source_id"], row["version"], row["value"]])
    return stream.getvalue().encode("utf-8")
