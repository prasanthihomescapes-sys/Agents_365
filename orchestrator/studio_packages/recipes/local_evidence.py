"""Strict local JSON and evidence digest primitives shared by Studio recipes."""
from hashlib import sha256
import json
import re

LIMIT = 32 * 1024


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return sha256(raw).hexdigest()


def identifier(value):
    return type(value) is str and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value) is not None


def shape(row, *keys):
    if type(row) is not dict or set(row) != set(keys):
        raise ValueError("Unexpected fields in local input.")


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
