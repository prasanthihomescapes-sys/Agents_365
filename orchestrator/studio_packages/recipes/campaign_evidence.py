"""Versioned local evidence adapter: accepts only the explicitly scoped snapshot."""
from hashlib import sha256
import json
import re

SKILL = "campaign.evidence@1"
FIELDS = ("audience", "objective", "offer", "blockers", "measure")
LIMIT = 32 * 1024


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return sha256(raw).hexdigest()


def identifier(value):
    return type(value) is str and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value) is not None


def shape(row, *keys):
    if type(row) is not dict or set(row) != set(keys):
        raise ValueError("Unexpected fields in campaign input.")


def decode_text(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= LIMIT:
        raise ValueError("Unsupported file size.")
    return raw.decode("utf-8")


def parse(raw):
    def pairs(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Duplicate field.")
        return result

    def invalid(_token):
        raise ValueError("Unsupported number.")

    return json.loads(decode_text(raw), object_pairs_hook=pairs, parse_constant=invalid)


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
