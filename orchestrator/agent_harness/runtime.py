"""Provider port plus an in-process, read-only reference transport handler."""
from hashlib import sha256
from typing import Protocol

from .a2a import VERSION, canonical, decode, response
from .okf import read
from .policy import Blocked, enforce, identifier


class KnowledgeInspector(Protocol):
    adapter_id: str

    def inspect(self, kind: str, title: str, markdown: str) -> dict: ...


class MetadataInspector:
    adapter_id = "offline-metadata-v1"

    def inspect(self, kind, title, markdown):
        return {"kind": kind, "title": title, "lineCount": len(markdown.splitlines())}


def handle(wire, *, version, principal, tenant, grant, knowledge, adapter: KnowledgeInspector, now):
    if version != VERSION:
        raise Blocked("a2a_version_denied")
    message, task, skill, pin = decode(wire)
    enforce(grant, principal, tenant, task, skill, pin, now)
    adapter_id = identifier(adapter.adapter_id)
    kind, title, markdown = read(knowledge, pin)
    result = adapter.inspect(kind, title, markdown)
    if (type(result) is not dict or set(result) != {"kind", "title", "lineCount"}
            or type(result["kind"]) is not str or type(result["title"]) is not str
            or result["kind"] != kind or result["title"] != title
            or type(result["lineCount"]) is not int or result["lineCount"] != len(markdown.splitlines())):
        raise Blocked("invalid_adapter_output")
    receipt = {"contractVersion": "agents365-harness@1", "task": task,
               "tenant": tenant, "principal": principal, "adapter": adapter_id, "skill": skill,
               "messageId": message, "requestSha256": sha256(wire).hexdigest(),
               "knowledgeSha256": pin, "outputSha256": sha256(canonical(result)).hexdigest(),
               "output": result, "authority": "none"}
    return response(message, receipt)
