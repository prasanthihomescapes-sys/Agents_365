"""Versioned local evidence adapter: accepts only the explicitly scoped snapshot."""
if __package__:
    from .local_evidence import LIMIT, decode_text, digest, identifier, parse, shape
else:
    from local_evidence import LIMIT, decode_text, digest, identifier, parse, shape

SKILL = "campaign.evidence@1"
FIELDS = ("audience", "objective", "offer", "blockers", "measure")


def collect(source, *, repo, scope, sections):
    """Return only requested sections. Reject mixed scopes before exposing any row."""
    shape(source, "repository", "scope", "records")
    if source["repository"] != repo or source["scope"] != scope:
        raise ValueError("Local evidence does not match the exported scope.")
    if type(source["records"]) is not list or len(source["records"]) > len(FIELDS):
        raise ValueError("Unexpected evidence inventory.")
    seen, refs = {}, set()
    for row in source["records"]:
        shape(row, "scope", "section", "source_id", "version", "value")
        if row["scope"] != scope or row["section"] not in FIELDS:
            raise ValueError("Evidence row is outside the allowed scope.")
        section = row["section"]
        if (section in seen or not identifier(row["source_id"]) or not identifier(row["version"])
                or type(row["value"]) is not str or not 1 <= len(row["value"]) <= 500
                or not row["value"].isprintable() or row["value"].strip() != row["value"]):
            raise ValueError("Ambiguous or unsupported evidence row.")
        identity = (row["source_id"], row["version"])
        if identity in refs:
            raise ValueError("Duplicate evidence source/version.")
        refs.add(identity)
        seen[section] = {"section": section, "value": row["value"], "source_id": row["source_id"],
                         "source_version": row["version"], "source_row_sha256": digest(row)}
    return {key: seen[key] for key in sections if key in seen}
