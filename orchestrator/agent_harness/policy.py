"""Narrow, deny-by-default internal handoff policy. Caller identity is set by the host."""
from dataclasses import dataclass
from datetime import datetime, timezone
import re


class Blocked(ValueError):
    pass


def identifier(value):
    if type(value) is not str or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", value):
        raise Blocked("invalid_identifier")
    return value


def digest(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise Blocked("invalid_digest")
    return value


@dataclass(frozen=True)
class LocalGrant:
    principal: str
    tenant: str
    task: str
    skill: str
    knowledge_sha256: str
    expires_at: datetime


def enforce(grant, principal, tenant, task, skill, knowledge_sha256, now):
    if not isinstance(grant, LocalGrant):
        raise Blocked("missing_grant")
    if (not isinstance(now, datetime) or now.tzinfo is None
            or not isinstance(grant.expires_at, datetime) or grant.expires_at.tzinfo is None):
        raise Blocked("invalid_lease_time")
    now_utc = now.astimezone(timezone.utc)
    expires = grant.expires_at.astimezone(timezone.utc)
    if not 0 < (expires - now_utc).total_seconds() <= 900:
        raise Blocked("invalid_lease_window")
    for value in (principal, tenant, task, skill):
        identifier(value)
    digest(knowledge_sha256)
    if (principal, tenant, task, skill, knowledge_sha256) != (
            grant.principal, grant.tenant, grant.task, grant.skill, grant.knowledge_sha256):
        raise Blocked("grant_scope_mismatch")
    if skill != "inspect-knowledge":
        raise Blocked("skill_denied")
