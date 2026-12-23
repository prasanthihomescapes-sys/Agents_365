"""Offline A2A 1.0 SendMessage wire subset; not an HTTP or discovery service."""
from hashlib import sha256
import json

from .policy import Blocked, digest, identifier

VERSION = "1.0"
MAX_WIRE = 16 * 1024


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def _fields(value, keys):
    if type(value) is not dict or set(value) != set(keys.split()):
        raise Blocked("unexpected_wire_fields")
    return value


def decode(raw):
    def pairs(items):
        value = dict(items)
        if len(value) != len(items):
            raise Blocked("duplicate_wire_field")
        return value

    if type(raw) is not bytes or not 0 < len(raw) <= MAX_WIRE:
        raise Blocked("wire_size")
    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        message = _fields(_fields(parsed, "message")["message"], "messageId role parts")
        if message["role"] != "ROLE_USER" or type(message["parts"]) is not list or len(message["parts"]) != 1:
            raise Blocked("unsupported_message_shape")
        part = _fields(message["parts"][0], "data mediaType")
        if part["mediaType"] != "application/json":
            raise Blocked("unsupported_media_type")
        intent = _fields(part["data"], "task skill knowledgeSha256")
        return identifier(message["messageId"]), identifier(intent["task"]), identifier(intent["skill"]), digest(intent["knowledgeSha256"])
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise Blocked("invalid_wire_json") from error


def request(message_id, task, skill, knowledge_sha256):
    payload = {"message": {"messageId": message_id, "role": "ROLE_USER", "parts": [{
        "data": {"task": task, "skill": skill, "knowledgeSha256": knowledge_sha256},
        "mediaType": "application/json",
    }]}}
    raw = canonical(payload)
    decode(raw)
    return raw


def response(message_id, receipt):
    response_id = sha256(canonical([message_id, receipt])).hexdigest()
    return canonical({"message": {"messageId": response_id, "role": "ROLE_AGENT",
                                  "parts": [{"data": receipt, "mediaType": "application/json"}]}})
