"""Provider port plus an in-process, read-only reference transport handler."""
from hashlib import sha256
from typing import Protocol

from .a2a import VERSION, canonical, decode, response
from .okf import read
from .policy import Blocked, enforce, identifier


class KnowledgeInspector(Protocol):
    adapter_id: str

    def inspect(self, kind: str, title: str, markdown: str) -> dict: ...


class ScopedInspector(KnowledgeInspector, Protocol):
    def inspect_context(self, kind: str, title: str, markdown: str, context: bytes) -> dict: ...


class MetadataInspector:
    adapter_id = "offline-metadata-v1"

    def inspect(self, kind, title, markdown):
        return {"kind": kind, "title": title, "lineCount": len(markdown.splitlines())}


    def inspect_context(self, kind, title, markdown, context):
        return {**self.inspect(kind, title, markdown), "contextSha256": sha256(context).hexdigest()}


def handle(wire, *, version, principal, tenant, grant, knowledge, adapter: KnowledgeInspector, now):
    return _handle(wire, version=version, principal=principal, tenant=tenant, grant=grant,
                   knowledge=knowledge, adapter=adapter, now=now, context=None)


def _handle(wire, *, version, principal, tenant, grant, knowledge, adapter, now, context):
    if version != VERSION:
        raise Blocked("a2a_version_denied")
    message, task, skill, pin = decode(wire)
    enforce(grant, principal, tenant, task, skill, pin, now)
    adapter_id = identifier(adapter.adapter_id)
    kind, title, markdown = read(knowledge, pin)
    fields = {"kind", "title", "lineCount"}
    if context is None:
        result = adapter.inspect(kind, title, markdown)
    else:
        fields.add("contextSha256")
        result = adapter.inspect_context(kind, title, markdown, context)
        if type(result) is not dict or result.get("contextSha256") != sha256(context).hexdigest():
            raise Blocked("adapter_context_digest_mismatch")
    if (type(result) is not dict or set(result) != fields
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
