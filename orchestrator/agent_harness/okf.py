"""OKF v0.3 producer and intentionally narrow, inert fixture reader."""
from hashlib import sha256
import json

from .policy import Blocked

MAX_OKF = 32 * 1024


def _text(value, max_length):
    if type(value) is not str or not 0 < len(value) <= max_length or not value.isprintable():
        raise Blocked("invalid_okf_metadata")
    return value


def concept(kind, title, body):
    # JSON string scalars are valid YAML; this profile never uses YAML object construction.
    kind, title = _text(kind, 80), _text(title, 160)
    if type(body) is not str or not body.strip() or any(ord(c) < 32 and c not in "\t\n" for c in body):
        raise Blocked("invalid_okf_body")
    try:
        raw = (f"---\ntype: {json.dumps(kind, ensure_ascii=False)}\n"
               f"title: {json.dumps(title, ensure_ascii=False)}\n---\n{body}").encode("utf-8")
    except UnicodeError as error:
        raise Blocked("invalid_okf_utf8") from error
    if len(raw) > MAX_OKF:
        raise Blocked("okf_size")
    return raw


def read(raw, pin):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_OKF:
        raise Blocked("okf_size")
    if sha256(raw).hexdigest() != pin:
        raise Blocked("knowledge_digest_mismatch")
    try:
        opening, kind, title, closing, body = raw.decode("utf-8").split("\n", 4)
        if opening != "---" or closing != "---" or not kind.startswith("type: ") or not title.startswith("title: "):
            raise Blocked("unsupported_okf_profile")
        k, t = json.loads(kind[6:]), json.loads(title[7:])
        if concept(k, t, body) != raw:
            raise Blocked("unsupported_okf_profile")
    except (ValueError, UnicodeError, RecursionError) as error:
        raise Blocked("invalid_or_out_of_profile_okf") from error
    return k, t, body
