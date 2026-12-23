"""Host-selected, offline coding handoff through Studio's existing private outbox.

Route labels identify the adapter used, not a verified person or paid model.
No stage/apply, credential, network or release operation is exposed here.
"""
from pathlib import Path

from core import fingerprint
from studio_builder_handoff import bounded_git, touched_paths
from studio_literal_builder import LiteralBuilder, edit_plan
from studio_maya_bridge import make_response
from studio_maya_inbox import (check_queue_request, queue_response, read_pickup, read_record, read_resume,
                               store_immutable)
from studio_packet_verify import is_digest
from studio_work_order import allowed

OPERATOR = "operator-reply@1"
LITERAL = "offline-literal@1"
VERSION = "studio-coding-adapter-assignment@1"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _live(outbox, repo, scope, request_pin):
    require(is_digest(request_pin), "Missing exact pickup pin.")
    require(type(scope) is tuple and len(scope) == 2 and type(scope[1]) is tuple
            and scope[0] == str(Path(repo).resolve()) and tuple(allowed(list(scope[1]))) == scope[1],
            "Expected the host's configured checkout and exact path scope.")
    check_queue_request(outbox, scope, request_pin, required=True)
    ticket = read_resume(outbox, scope, request_pin)
    request = read_pickup(outbox, repo, request_pin)
    record = ticket["record"]
    order = record["order"]
    require(request == record["request"] and order["work_order_sha256"] == fingerprint(order["work_order"])
            and order["work_order"]["allow_paths"] == list(scope[1])
            and request["context"]["authority"]["allow_paths"] == list(scope[1]),
            "Pickup, work order and task scope must match.")
    return ticket, request


def _assignment(ticket, request, route, edit):
    require(route in (OPERATOR, LITERAL), "Unregistered offline adapter route.")
    if route == LITERAL:
        intent_pin = fingerprint(edit_plan(edit, request))
    else:
        require(edit is None, "Operator route does not accept a literal edit.")
        intent_pin = None
    return {"version": VERSION, "route": route, "request_sha256": fingerprint(request),
            "ticket_sha256": fingerprint(ticket), "scope_sha256": ticket["scope_sha256"],
            "work_order_sha256": ticket["record"]["order"]["work_order_sha256"],
            "contract_sha256": request["contract_sha256"], "intent_sha256": intent_pin,
            "release_authorized": False}


def prepare_assignment(outbox, repo, scope, request_pin, route, *, edit=None):
    """Inspect a queued and published ticket before pinning the proposed route."""
    ticket, request = _live(outbox, repo, scope, request_pin)
    return _assignment(ticket, request, route, edit)


def deliver_assignment(outbox, repo, scope, request_pin, assignment, assignment_pin,
                       *, response=None, response_pin=None, edit=None):
    """Validate and deposit one proposal; external replies are untrusted bytes.

    The host must independently supply the assignment pin, and, for an operator
    reply, a selected response pin. The caller cannot select a provider URL,
    executable, checkout file, or credential via a response field.
    """
    require(type(assignment) is dict and is_digest(assignment_pin)
            and fingerprint(assignment) == assignment_pin, "Assignment does not match its host pin.")
    ticket, request = _live(outbox, repo, scope, request_pin)
    route = assignment.get("route")
    require(assignment == _assignment(ticket, request, route, edit),
            "Assignment does not match current ticket, scope, route or edit.")
    name = f"adapter-binding-{request_pin}.json"
    try:
        prior = read_record(outbox, repo, name)
    except FileNotFoundError:
        prior = None
    if prior is not None:
        require(type(prior) is dict and set(prior) == {"assignment_sha256", "response_sha256", "response"}
                and prior["assignment_sha256"] == assignment_pin
                and prior["response_sha256"] == fingerprint(prior["response"]),
                "This request already has a different or invalid adapter reservation.")
    if route == LITERAL:
        require(response is None and response_pin is None, "Literal route cannot import a response.")
        if prior is None:
            raw_patch = LiteralBuilder(repo, request, edit).propose(request)
            response = make_response(request, raw_patch.decode("utf-8"))
        else:
            response = prior["response"]
    else:
        require(type(response) is dict and is_digest(response_pin) and fingerprint(response) == response_pin
                and type(response.get("patch")) is str
                and response == make_response(request, response["patch"]),
                "Operator response is not pinned to this request.")
    require(type(response) is dict and type(response.get("patch")) is str
            and response == make_response(request, response["patch"]), "Invalid adapter response.")
    raw_patch = response["patch"].encode("utf-8")
    # Fixed read-only git operations: no patch is applied and no candidate is run.
    require(touched_paths(repo, raw_patch) == list(scope[1]), "Proposal changes paths outside its exact scope.")
    require(not bounded_git(repo, "apply", "--summary", "-", patch=raw_patch),
            "This adapter supports text edits only, not file or mode transitions.")
    bounded_git(repo, "apply", "--check", "-", patch=raw_patch)
    current_ticket, current_request = _live(outbox, repo, scope, request_pin)
    require(assignment == _assignment(current_ticket, current_request, route, edit), "Ticket changed before deposit.")
    binding = {"assignment_sha256": assignment_pin, "response_sha256": fingerprint(response)}
    # Reserve before deposit so a second adapter cannot replace this ticket's proposal.
    # An interrupted deposit can retry the identical reservation.
    store_immutable(outbox, repo, name, {**binding, "response": response})
    queued = queue_response(outbox, repo, current_request, request_pin, response)
    return {**queued, **binding, "route": route, "patch_sha256": response["patch_sha256"],
            "work_order_sha256": assignment["work_order_sha256"], "scope_sha256": ticket["scope_sha256"],
            "ticket_sha256": assignment["ticket_sha256"], "provider_called": False}
