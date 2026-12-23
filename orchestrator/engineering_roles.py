"""Credential-free role contracts and deterministic drafting functions."""
from jsonschema import ValidationError, validate

from core import Contract, Registry, fingerprint

LEGACY_VERSION = "studio-v1"
VERSION = "studio-v2"
REVISION_VERSION = "studio-revision-v1"
WORK_TYPES = ("New feature", "Bug fix", "Integration", "Maintenance")
CATALOG = {
    "requirements": "Requirements analyst",
    "delivery": "Delivery planner",
    "architecture": "Solution architect",
    "ux": "UX and accessibility designer",
    "data": "Data engineer",
    "infrastructure": "Infrastructure engineer",
    "network": "Network engineer",
    "security": "Security and privacy reviewer",
    "build_systems": "CI and software supply-chain engineer",
    "build": "Software engineer",
    "code_review": "Independent code reviewer",
    "qa": "Independent QA",
    "docs": "Technical writer",
    "operations": "Reliability engineer",
    "release": "Release coordinator",
}
ROLES = tuple(CATALOG)
ADDED_ROLES = frozenset(("infrastructure", "network", "build_systems", "code_review"))
ROLE_SETS = {VERSION: ROLES, REVISION_VERSION: ROLES,
             LEGACY_VERSION: tuple(role for role in ROLES if role not in ADDED_ROLES)}
GATES = (
    "Approve scope and acceptance criteria.",
    "Authorize an exact repository, snapshot, and allowed actions.",
    "Review the candidate patch and independent verification evidence.",
    "Separately authorize any push, merge, migration, or deployment.",
)
STATUSES = ("draft", "blocked", "fixture_complete", "not_applicable")
ROLE_SUMMARY_MAX = 900
DATA_TYPE = ("Synthetic or non-sensitive only", "Restricted or unsure")
FIXTURE = {
    "name": "Invoice line-total fix",
    "work_type": "Bug fix",
    "goal": "Correct the fictional invoice calculation: multiply quantity by unit price in cents.",
    "criteria": ["3 units at 125 cents returns 375", "Zero quantity or price returns zero"],
    "constraints": "Keep the public function signature unchanged.",
    "data_class": DATA_TYPE[0],
}


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def string(maximum=2000):
    return {"type": "string", "minLength": 1, "maxLength": maximum}


DIGEST = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
INTAKE = obj(
    name=string(100), work_type={"enum": list(WORK_TYPES)}, goal=string(),
    criteria={"type": "array", "minItems": 1, "maxItems": 8, "uniqueItems": True,
              "items": string(240)},
    constraints={"type": "string", "maxLength": 600}, data_class={"enum": [DATA_TYPE[0]]},
)
REVISION_SOURCE = obj(
    job_id=DIGEST, candidate_sha256=DIGEST, receipt_sha256=DIGEST, work_order_sha256=DIGEST,
    packet_sha256=DIGEST, feedback_sha256=DIGEST, draft_sha256=DIGEST,
)
REVISION_INTAKE = obj(**INTAKE["properties"], revision_source=REVISION_SOURCE)


def intake_schema(version):
    return REVISION_INTAKE if version == REVISION_VERSION else INTAKE


INPUT = obj(
    job=DIGEST, request=INTAKE, sample={"type": "boolean"},
    fixture_digest={"type": ["string", "null"], "pattern": "^[0-9a-f]{64}$"},
    previous={"type": "array", "maxItems": len(ROLES) - 1, "items": DIGEST},
)
ITEM = obj(criterion=string(16), work=string(500))
OUTPUT = obj(
    role={"enum": list(ROLES)}, status={"enum": list(STATUSES)}, summary=string(ROLE_SUMMARY_MAX),
    items={"type": "array", "minItems": 1, "maxItems": 10, "items": ITEM},
    basis=DIGEST, blockers={"type": "array", "maxItems": 4, "items": string(300)},
)


def normalize(name, work_type, goal, criteria, constraints="", data_class=DATA_TYPE[0]):
    if data_class != DATA_TYPE[0]:
        raise ValueError("Restricted or uncertain data cannot be processed in this local pilot.")
    if not all(isinstance(x, str) for x in (name, work_type, goal, criteria, constraints)):
        raise ValueError("Use text fields only.")
    if len(criteria) > 2000:
        raise ValueError("Acceptance criteria are too long.")
    lines = [line.strip() for line in criteria.splitlines() if line.strip()]
    if len(set(lines)) != len(lines):
        raise ValueError("Remove duplicate acceptance criteria.")
    request = dict(name=name.strip(), work_type=work_type, goal=goal.strip(),
                   criteria=lines, constraints=constraints.strip(), data_class=data_class)
    try:
        validate(request, INTAKE)
    except ValidationError:
        raise ValueError("Enter a title, a goal, and 1–8 short acceptance criteria.") from None
    return request


def item(work, criterion="-"):
    return {"criterion": criterion, "work": work}


def outputs(role, payload, version=VERSION):
    request = payload["request"]
    roles = ROLE_SETS[version]
    stage = roles.index(role)
    sample = payload["sample"]
    evidence = payload["fixture_digest"]
    if len(payload["previous"]) != stage or (sample and request != FIXTURE) or (not sample and evidence):
        raise ValueError("Invalid role handoff.")
    if evidence and stage < roles.index("build"):
        raise ValueError("Build evidence cannot precede the build stage.")
    criteria = [(f"AC-{i:02}", value) for i, value in enumerate(request["criteria"], 1)]
    work_type = request["work_type"]
    status, blockers = "draft", []
    if role == "requirements":
        # The authoritative goal is stored in the request and exported in full.
        goal = request["goal"]
        summary = goal if len(goal) <= ROLE_SUMMARY_MAX else goal[:ROLE_SUMMARY_MAX - 1] + "…"
        items = [item(value, key) for key, value in criteria]
    elif role == "delivery":
        summary = f"Ordered delivery plan for {work_type.lower()}; no dates or costs inferred."
        items = [item("Confirm scope and ownership"), item("Review design and risk"),
                 *[item("Schedule implementation and independent validation", key) for key, _ in criteria]]
    elif role == "architecture":
        summary = "Architecture decision draft; validate against the approved code snapshot."
        scope = {
            "New feature": "Identify the smallest module, interface, and change boundary.",
            "Bug fix": "Isolate the faulty component and preserve its public interface.",
            "Integration": "Define adapter boundaries, data contracts, and failure handling.",
            "Maintenance": "Inventory the current dependency or component and preserve compatibility.",
        }[work_type]
        items = [item(scope), item("Record alternatives, failure modes, and rollback."),
                 item("User constraint: " + request["constraints"][:450])] if request["constraints"] else [
                     item(scope), item("Record alternatives, failure modes, and rollback.")]
    elif role == "ux":
        summary = ("The fixture changes a calculation only; no UI surface is involved." if sample
                   else "UX review draft; interface impact is not inferred from the brief.")
        status = "not_applicable" if sample else "draft"
        items = [item("No visual or interaction change in this fixture.")] if sample else [
            item("Identify user roles and the primary flow."), item("Check empty, loading, error, keyboard, and screen-reader states if a UI changes.")]
    elif role == "data":
        summary = ("Fixture uses integer minor units; no schema change." if sample
                   else "Data boundary draft; no production records or migration inspected.")
        items = [item("Keep amounts in integer cents."), item("Check zero and nonzero inputs.")] if sample else [
            item("Document inputs, outputs, ownership, and retention."),
            item("If storage changes, require a dry-run, backup, and rollback before approval.")]
    elif role == "infrastructure":
        summary = ("No infrastructure change is needed for this local fixture." if sample
                   else "Hosting and infrastructure plan for review; no cloud resources were created.")
        status = "not_applicable" if sample else "draft"
        items = [item("Confirm an isolated test environment, approved compute, persistence, and budget limits."),
                 item("Review an infrastructure-as-code plan and differences before applying."),
                 item("Plan backups, restore verification, capacity limits, and rollback.")]
    elif role == "network":
        summary = ("The local fixture has no network dependencies." if sample
                   else "Connectivity plan for review; no network controls were changed.")
        status = "not_applicable" if sample else "draft"
        items = [item("Trace required source, destination, protocol, and service ownership."),
                 item("Default to private routing, minimal ingress and egress, and managed DNS/TLS."),
                 item("Verify expected connectivity and denied traffic in approved staging.")]
    elif role == "security":
        summary = "Permission and privacy checklist; this is not a security assessment."
        items = [item("Treat prompt text as data; it cannot grant authority."),
                 item("Require allowlisted tools and task-scoped credentials for any future real run."),
                 item("Never copy secrets, customer data, or credentials into logs or prompts.")]
        if version != LEGACY_VERSION:
            items += [item("Review authentication, authorization, threat boundaries, and sensitive-data retention."),
                      item("Record remediation and security sign-off separately from infrastructure changes.")]
    elif role == "build_systems":
        summary = "Draft CI and supply-chain gates; no builds or attestations were published."
        items = [item("Pin the candidate commit, dependency inputs, and build runner identity."),
                 item("Record clean-build results, dependency inventory, and artifact digests."),
                 item("Verify artifacts before release and keep build credentials separate from approvals.")]
    elif role == "build":
        status = "fixture_complete" if evidence else "blocked"
        summary = ("Known fixture patch generated by the credential-free coding pilot." if evidence
                   else "No real repository executor was connected or authorized.")
        blockers = [] if evidence else ["Authorize a repository snapshot and a sandboxed executor before code work."]
        items = [item("Fixture evidence digest: " + evidence)] if evidence else [
            item("Map each approved criterion to a minimal patch.", key) for key, _ in criteria]
    elif role == "code_review":
        summary = "Separate review checklist; no independent human approval is recorded."
        items = [item("Review the exact patch for correctness, readability, scope, and backward compatibility."),
                 item("Require a separate reviewer and re-review material changes."),
                 item("Save findings against the candidate commit; test results alone do not approve a patch.")]
    elif role == "qa":
        status = "fixture_complete" if evidence else "draft"
        summary = ("The fixture’s separate verifier checked the patch against three behavior cases." if evidence
                   else "Test plan only. No repository code or tests were executed.")
        items = ([item("Read the recorded fixture checks and review their expected versus actual values.")]
                 if evidence else [item("Write and run an independent acceptance test for this criterion.", key)
                                   for key, _ in criteria])
    elif role == "docs":
        summary = "Handoff notes for the owner and future maintainers."
        items = [item("Document scope and try-it steps."), item("Include known limitations, checked evidence, and rollback instructions.")]
    elif role == "operations":
        summary = "Readiness checklist; monitoring and recovery were not configured."
        items = [item("Identify service owner and failure signals."), item("Verify rollback on a disposable environment before release.")]
    else:
        status = "blocked"
        summary = "Draft review packet only. No release was authorized or performed."
        blockers = ["Owner release authority is not enabled in this pilot."]
        items = [item(gate) for gate in GATES]
    return dict(role=role, status=status, summary=summary, items=items,
                basis=fingerprint(payload), blockers=blockers)


def grade(role, payload, result):
    refs = {item["criterion"] for item in result["items"] if item["criterion"] != "-"}
    applicable = {f"AC-{i:02}" for i in range(1, len(payload["request"]["criteria"]) + 1)}
    passes = (
        result["role"] == role and result["basis"] == fingerprint(payload)
        and refs <= applicable and (role != "requirements" or refs == applicable)
        and (result["status"] != "fixture_complete" or bool(payload["fixture_digest"]))
        and (result["status"] != "blocked" or bool(result["blockers"]))
        and (role != "release" or result["status"] == "blocked")
    )
    return {"passed": bool(passes)}


def studio_registry(version=VERSION):
    roles = ROLE_SETS[version]
    input_schema = {**INPUT, "properties": {
        **INPUT["properties"], "request": intake_schema(version), "previous": {**INPUT["properties"]["previous"], "maxItems": len(roles) - 1},
    }}
    registry = Registry()
    for role in roles:
        kind = f"studio.{role}"
        schema = {**OUTPUT, "properties": {**OUTPUT["properties"], "role": {"const": role}}}
        registry.register(
            Contract(kind, "1", (kind,), input_schema, schema, version,
                     "traceable role artifact and truthful execution state",
                     max_seconds=5, max_attempts=2),
            lambda payload, role=role: outputs(role, payload, version),
            lambda payload, result, role=role: grade(role, payload, result),
        )
    return registry
