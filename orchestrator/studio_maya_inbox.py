"""Private local handoff for approved Maya requests and unapproved responses."""
import argparse
import hmac
import json
from itertools import islice
import os
from contextlib import contextmanager
from pathlib import Path
import secrets
import stat
import time

from core import fingerprint
from engineering_roles import normalize
from studio_builder_handoff import prepare_builder
from studio_literal_builder import SKILL as WORKER_SKILL, edit_plan
from studio_maya_bridge import MAX_WIRE, REQUEST_VERSION, make_request, make_response
from studio_packet_verify import is_digest, object_pairs, reject_constant
from studio_work_order import snapshot, status
from studio_work_order_ui import repository_order

SETTING = "AGENTS365_STUDIO_MAYA_OUTBOX"
VERSION = "studio-maya-outbox-v1"
RESUME_VERSION = "studio-maya-resume-v1"
QUEUE_DIRECTORY = "studio-work-queue"
QUEUE_LIMIT = 100
DEPENDENCY_VERSION = "studio-maya-resume-v2"
REVIEW_VERSION = "studio-queue-review-v1"


def check_private_directory(fd):
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("The outbox must be owned by the Studio user with mode 0700.")


@contextmanager
def private_directory(root, repo, *, queue=False, create=False):
    path = Path(root)
    if not path.is_absolute() or not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("Configure an absolute private local outbox.")
    if path.resolve().is_relative_to(Path(repo).resolve()):
        raise ValueError("The outbox must stay outside the source checkout.")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        check_private_directory(fd)
        if not queue:
            yield fd
            return
        if create:
            try:
                os.mkdir(QUEUE_DIRECTORY, mode=0o700, dir_fd=fd)
                os.fsync(fd)
            except FileExistsError:
                pass
        child = os.open(QUEUE_DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        try:
            check_private_directory(child)
            yield child
        finally:
            os.close(child)
    finally:
        os.close(fd)


def record_name(packet, scope):
    return fingerprint([packet, scope]) + ".json"


def exact_record(packet, handoff, scope, order):
    order = repository_order(packet, handoff, scope, prior=order)
    repo, paths = scope
    pin = order["work_order_sha256"]
    child = prepare_builder(Path(repo), packet, order["work_order"], pin, list(paths))
    request = make_request(Path(repo), packet, order, child, pin, child["contract_sha256"])
    return {"version": VERSION, "order": order, "request": request}


def write_record(root, repo, name, record, *, immutable=False, queue=False):
    data = json.dumps(record, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_WIRE:
        raise ValueError("The request exceeds its size bound.")
    with private_directory(root, repo, queue=queue, create=queue) as directory:
        temporary = "." + secrets.token_hex(16)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            if immutable:
                os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
                os.unlink(temporary, dir_fd=directory)
            else:
                os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass


def read_record(root, repo, name, *, queue=False):
    with private_directory(root, repo, queue=queue) as directory:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                raise ValueError("The saved request is not a private regular file.")
            data = source.read(MAX_WIRE + 1)
    return decode_record(data)


def decode_record(data):
    if not 0 < len(data) <= MAX_WIRE:
        raise ValueError("Invalid Maya envelope size.")
    return json.loads(data.decode("utf-8"), object_pairs_hook=object_pairs,
                      parse_constant=reject_constant)


def save_outbox(root, packet, handoff, scope, order):
    """Call only on explicit local operator approval; never store a response or a secret."""
    record = exact_record(packet, handoff, scope, order)
    write_record(root, scope[0], record_name(packet, scope), record)
    return record


def load_outbox(root, packet, handoff, scope):
    """Never trust the saved bytes alone: rederive and check the exact live scope."""
    record = read_record(root, scope[0], record_name(packet, scope))
    if not isinstance(record, dict) or not isinstance(record.get("order"), dict):
        raise ValueError("Invalid saved request.")
    if record != exact_record(packet, handoff, scope, record["order"]):
        raise ValueError("Saved request does not match the current scope.")
    return record



def plain_brief(brief):
    fields = {"name", "work_type", "goal", "criteria", "constraints", "data_class"}
    if (not isinstance(brief, dict) or set(brief) != fields
            or not isinstance(brief["criteria"], list) or not all(isinstance(x, str) for x in brief["criteria"])):
        raise ValueError("Only a normalized original project brief can be saved for direct resume.")
    brief_check = normalize(brief["name"], brief["work_type"], brief["goal"], "\n".join(brief["criteria"]),
                            brief["constraints"], brief["data_class"])
    if brief != brief_check:
        raise ValueError("Saved project brief is not canonical.")
    return brief_check


def resume_name(pin):
    if not is_digest(pin):
        raise ValueError("The exact request SHA-256 is required.")
    return "resume-" + pin + ".json"


def save_resume(root, packet, handoff, scope, order, *, depends_on=None):
    """Explicit opt-in: atomically save an exact request and its non-sensitive brief."""
    brief = plain_brief(packet["request"])
    record = exact_record(packet, handoff, scope, order)
    ticket = {"version": RESUME_VERSION, "scope_sha256": fingerprint(scope),
              "brief": brief, "record": record}
    pin = fingerprint(record["request"])
    if depends_on is not None:
        if depends_on == pin:
            raise ValueError("A ticket cannot depend on itself.")
        predecessor = queue_ticket(root, scope[0], depends_on)
        check_resume(predecessor, depends_on)
        if (predecessor["scope_sha256"] != ticket["scope_sha256"]
                or checkout_pin(predecessor) != checkout_pin(ticket)):
            raise ValueError("The prerequisite must use the same checkout and file scope.")
        ticket.update(version=DEPENDENCY_VERSION, depends_on=depends_on)
    sealed = {"ticket": ticket, "ticket_sha256": fingerprint(ticket)}
    store_immutable(root, scope[0], resume_name(pin), sealed, queue=True)
    return record


def check_resume(ticket, pin):
    fields = {"version", "scope_sha256", "brief", "record"}
    if not isinstance(ticket, dict):
        raise ValueError("Invalid saved queue ticket.")
    version = ticket.get("version")
    if version == DEPENDENCY_VERSION:
        fields.add("depends_on")
        if not is_digest(ticket.get("depends_on")) or ticket["depends_on"] == pin:
            raise ValueError("Invalid queued prerequisite.")
    if (version not in (RESUME_VERSION, DEPENDENCY_VERSION) or set(ticket) != fields
            or not is_digest(ticket["scope_sha256"])
            or fingerprint(ticket["record"]["request"]) != pin):
        raise ValueError("Saved ticket does not match the requested scope.")
    work = ticket["record"]["order"]["work_order"]
    created, expires = work["created_at"], work["expires_at"]
    if (type(created) is not int or type(expires) is not int
            or not 0 <= created < expires <= 253402300799
            or ticket["record"]["request"]["context"]["authority"]["expires_at"] != expires):
        raise ValueError("Saved request has invalid timing evidence.")
    plain_brief(ticket["brief"])
    return created, expires


def queue_ticket(root, repo, pin):
    sealed = read_record(root, repo, resume_name(pin), queue=True)
    ticket = sealed["ticket"]
    if set(sealed) != {"ticket", "ticket_sha256"} or sealed["ticket_sha256"] != fingerprint(ticket):
        raise ValueError("Saved queue entry does not match its checksum.")
    return ticket


class QueueBlocked(ValueError):
    """An exact queued request has not earned permission to resume."""


def checkout_pin(ticket):
    authority = ticket["record"]["request"]["context"]["authority"]
    return authority["base_commit"], authority["base_tree"]


def queue_review_name(pin):
    return "review-" + resume_name(pin)


def queue_review(root, scope, pin, ticket):
    sealed = read_record(root, scope[0], queue_review_name(pin), queue=True)
    proof = sealed["proof"]
    fields = {"version", "ticket_sha256", "candidate_sha256", "builder_receipt_sha256",
              "capsule_sha256", "snapshot_sha256", "output_sha256", "status",
              "release_authorized"}
    if (set(sealed) != {"proof", "proof_sha256"} or fingerprint(proof) != sealed["proof_sha256"]
            or set(proof) != fields or proof["version"] != REVIEW_VERSION
            or proof["ticket_sha256"] != fingerprint(ticket)
            or proof["status"] != "ready_for_human_review" or proof["release_authorized"] is not False
            or not all(is_digest(proof[k]) for k in fields if k.endswith("_sha256"))):
        raise ValueError("Prerequisite QA receipt is invalid.")
    return proof


def require_prerequisites(root, scope, pin, ticket):
    """Check recorded outcomes, not ticket labels or the existence of a staged patch."""
    seen = {pin}
    child = ticket
    while (dep := child.get("depends_on")) is not None:
        if dep in seen or len(seen) >= QUEUE_LIMIT:
            raise QueueBlocked("Prerequisite chain is cyclic or exceeds the queue limit.")
        seen.add(dep)
        try:
            predecessor = queue_ticket(root, scope[0], dep)
            check_resume(predecessor, dep)
            if (predecessor["scope_sha256"] != fingerprint(scope)
                    or checkout_pin(predecessor) != checkout_pin(ticket)):
                raise ValueError("Prerequisite has different scope.")
            queue_review(root, scope, dep, predecessor)
        except FileNotFoundError:
            raise QueueBlocked(f"Prerequisite {dep[:12]} is missing a verified QA receipt.") from None
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            raise QueueBlocked(f"Prerequisite {dep[:12]} has invalid or mismatched evidence.") from None
        child = predecessor


def save_queue_review(root, scope, request, record, packet, replay, capsule, digest, result, run_id):
    """Controller-only: reconcile the live candidate and observed QA, not uploaded evidence."""
    from studio_release_skills import review_handoff

    pin = fingerprint(request)
    try:
        ticket = queue_ticket(root, scope[0], pin)
    except FileNotFoundError:
        return False
    require_live_request(scope[0], request, pin)
    check_resume(ticket, pin)
    if (ticket["scope_sha256"] != fingerprint(scope)
            or ticket["record"]["request"] != request
            or ticket["record"]["order"]["work_order_sha256"] != record["work_order_sha256"]):
        raise ValueError("QA review does not match this queued ticket.")
    require_prerequisites(root, scope, pin, ticket)
    # An existing, verified receipt stays immutable even if a later QA run's output differs.
    try:
        queue_review(root, scope, pin, ticket)
    except FileNotFoundError:
        pass
    else:
        return True
    checked = review_handoff(record, packet, replay, capsule, digest, result, run_id,
                             langgraph=replay["langgraph"])
    if checked["status"] != "ready_for_human_review" or checked["release_authorized"] is not False:
        raise ValueError("Independent QA and release-review evidence are not verified.")
    proof = {k: result[k] for k in ("candidate_sha256", "builder_receipt_sha256", "capsule_sha256",
                                    "snapshot_sha256", "output_sha256")}
    proof.update(version=REVIEW_VERSION, ticket_sha256=fingerprint(ticket),
                 status=checked["status"], release_authorized=False)
    store_immutable(root, scope[0], queue_review_name(pin),
                    {"proof": proof, "proof_sha256": fingerprint(proof)}, queue=True)
    return True


def check_queue_request(root, scope, pin, *, required=False):
    try:
        ticket = queue_ticket(root, scope[0], pin)
    except FileNotFoundError:
        if required:
            raise QueueBlocked("The saved queue ticket is missing.")
        return
    check_resume(ticket, pin)
    if ticket["scope_sha256"] != fingerprint(scope):
        raise QueueBlocked("The saved queue ticket has different scope.")
    require_prerequisites(root, scope, pin, ticket)


def read_resume(root, scope, pin):
    """Read one selected request; do not reinstate its authority here."""
    try:
        ticket = queue_ticket(root, scope[0], pin)
    except FileNotFoundError:
        ticket = read_record(root, scope[0], resume_name(pin))
    created, expires = check_resume(ticket, pin)
    if ticket["scope_sha256"] != fingerprint(scope):
        raise ValueError("Saved ticket does not match the requested scope.")
    if not created <= time.time() < expires:
        raise ValueError("Saved request is expired or not yet active.")
    require_prerequisites(root, scope, pin, ticket)
    return ticket


def list_work_queue(root, scope):
    """Return only explicitly queued metadata for this checkout and allowed paths."""
    entries = []
    invalid = 0
    with private_directory(root, scope[0]):
        try:
            with private_directory(root, scope[0], queue=True) as fd, os.scandir(fd) as files:
                inspected = [item.name for item in islice(files, QUEUE_LIMIT * 2 + 1)]
                names = [name for name in inspected if not name.startswith("review-resume-")]
                if len(inspected) > QUEUE_LIMIT * 2:
                    raise ValueError("The saved work queue is over its listing limit.")
        except FileNotFoundError:
            names = []
    if len(names) > QUEUE_LIMIT:
        raise ValueError("The saved work queue is over its listing limit.")
    now = time.time()
    scope_pin = fingerprint(scope)
    for name in names:
        if name.startswith("."):  # Ignore unpublished atomic-write temporaries.
            continue
        pin = name[7:-5]
        try:
            if resume_name(pin) != name:
                raise ValueError("Unexpected queue entry.")
            ticket = queue_ticket(root, scope[0], pin)
            if ticket["scope_sha256"] != scope_pin:
                continue
            created, expires = check_resume(ticket, pin)
            entry = {"request_sha256": pin, "title": ticket["brief"]["name"],
                     "created_at": created, "expires_at": expires,
                     "status": "expired" if now >= expires else
                               "not_yet_active" if now < created else "saved"}
            if entry["status"] == "saved":
                try:
                    require_prerequisites(root, scope, pin, ticket)
                except QueueBlocked as exc:
                    entry.update(status="blocked", reason=str(exc))
                else:
                    # This is display evidence only: the queue status and resume gate do not change.
                    try:
                        queue_review(root, scope, pin, ticket)
                    except FileNotFoundError:
                        entry["review_status"] = "not_recorded"
                    except (OSError, ValueError, TypeError, KeyError, RecursionError):
                        entry["review_status"] = "unverified"
                    else:
                        try:
                            require_live_request(Path(scope[0]), ticket["record"]["request"], pin)
                        except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
                            entry["review_status"] = "unverified"
                        else:
                            entry["review_status"] = "ready_for_human_review"
            entries.append(entry)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            invalid += 1
    return sorted(entries, key=lambda entry: (entry["created_at"], entry["request_sha256"])), invalid


def verify_resume(ticket, packet, handoff, scope, pin):
    """Reproduce the original work order and request from fresh, verified planning evidence."""
    record = ticket["record"]
    expected = exact_record(packet, handoff, scope, record["order"])
    if (ticket["scope_sha256"] != fingerprint(scope) or ticket["brief"] != packet["request"]
            or expected != record or fingerprint(expected["request"]) != pin):
        raise ValueError("Saved request does not reproduce the current verified review.")
    return expected



def response_name(request_pin, response_pin):
    if not is_digest(request_pin) or not is_digest(response_pin):
        raise ValueError("Exact request and response SHA-256 values are required.")
    return f"response-{request_pin}-{response_pin}.json"


def current_request(request):
    expiry = request["context"]["authority"]["expires_at"]
    if type(expiry) is not int or not time.time() < expiry or request["release_authorized"] is not False:
        raise ValueError("The coding request is expired or invalid.")
    return fingerprint(request)


def pickup_name(request_pin):
    if not is_digest(request_pin):
        raise ValueError("The exact request SHA-256 is required.")
    return f"pickup-{request_pin}.json"


def require_live_request(repo, request, request_pin):
    if (not is_digest(request_pin) or not hmac.compare_digest(current_request(request), request_pin)
            or set(request) != {"version", "recipient", "context", "contract_sha256", "release_authorized"}
            or request["version"] != REQUEST_VERSION or request["recipient"] != "maya"):
        raise ValueError("The exact current Maya request is required.")
    authority = request["context"]["authority"]
    if snapshot(repo) != {key: authority[key] for key in ("base_commit", "base_tree")} or status(repo):
        raise ValueError("The request must reference the unchanged source checkout.")


def store_immutable(root, repo, name, document, *, queue=False):
    try:
        write_record(root, repo, name, document, immutable=True, queue=queue)
    except FileExistsError:
        if read_record(root, repo, name, queue=queue) != document:
            raise ValueError("Saved handoff does not match its original content.") from None
        return True
    return False


def publish_pickup(root, repo, packet, order, child, order_pin, child_pin, request):
    """Publish only the approved Builder projection, never the private review or brief."""
    expected = make_request(repo, packet, order, child, order_pin, child_pin)
    if request != expected:
        raise ValueError("The request does not reproduce the live approved work order.")
    pin = fingerprint(expected)
    require_live_request(repo, expected, pin)
    return store_immutable(root, repo, pickup_name(pin), expected)


def read_pickup(root, repo, request_pin):
    """Read one explicitly published request; never search the directory."""
    request = read_record(root, repo, pickup_name(request_pin))
    require_live_request(repo, request, request_pin)
    return request


def queue_response(root, repo, request, request_pin, response):
    """Deposit unapproved response bytes only; never stage or infer approval."""
    require_live_request(repo, request, request_pin)
    if response != make_response(request, response["patch"]):
        raise ValueError("The response does not bind the request.")
    response_pin = fingerprint(response)
    reused = store_immutable(root, repo, response_name(request_pin, response_pin), response)
    return {"status": "queued_unapproved", "request_sha256": request_pin, "response_sha256": response_pin,
            "reused": reused, "staging_authorized": False, "release_authorized": False}


WORKER_DRAFT_VERSION = "studio-offline-worker-draft-v1"


def worker_name(request_pin):
    if not is_digest(request_pin):
        raise ValueError("The exact request SHA-256 is required.")
    return f"worker-{request_pin}.json"


def worker_draft(root, repo, request):
    """Read only the draft bound to this live request, never an approval."""
    pin = current_request(request)
    require_live_request(repo, request, pin)
    record = read_record(root, repo, worker_name(pin))
    body = record["draft"]
    if (set(record) != {"draft", "draft_sha256"} or record["draft_sha256"] != fingerprint(body)
            or set(body) != {"version", "plan", "response"} or body["version"] != WORKER_DRAFT_VERSION
            or body["plan"] != edit_plan(body["plan"]["edit"], request)
            or body["response"] != make_response(request, body["response"]["patch"])):
        raise ValueError("The saved worker draft does not match the live request and evidence.")
    return body


def save_worker_draft(root, repo, request, plan, response):
    """Atomically bind response and recovery evidence without granting staging approval."""
    pin = current_request(request)
    require_live_request(repo, request, pin)
    if plan != edit_plan(plan["edit"], request) or response != make_response(request, response["patch"]):
        raise ValueError("The worker draft does not match the approved scope.")
    draft = {"version": WORKER_DRAFT_VERSION, "plan": plan, "response": response}
    reused = store_immutable(root, repo, worker_name(pin), {"draft": draft, "draft_sha256": fingerprint(draft)})
    return worker_receipt(draft, reused=reused)


def worker_receipt(draft, *, reused):
    response = draft["response"]
    return {"status": "queued_unapproved", "request_sha256": response["request_sha256"],
            "response_sha256": fingerprint(response), "patch_sha256": response["patch_sha256"],
            "worker_skill": WORKER_SKILL, "edit_plan_sha256": fingerprint(draft["plan"]),
            "reused": reused, "provider_called": False, "staging_authorized": False,
            "release_authorized": False}


def read_queued_response(root, repo, request, approved_response):
    """Look up exactly one file, selected by the separately reviewed digest."""
    name = response_name(current_request(request), approved_response)
    try:
        response = read_record(root, repo, name)
    except FileNotFoundError:
        response = worker_draft(root, repo, request)["response"]
    if (not hmac.compare_digest(fingerprint(response), approved_response)
            or response != make_response(request, response["patch"])):
        raise ValueError("The queued response does not match the exact request and approved response.")
    return response


def read_cli_input(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("Select a regular file for the local handoff.")
        return decode_record(source.read(MAX_WIRE + 1))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Pick up an approved Maya request or deposit an unapproved response.")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--outbox", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--request-sha256", required=True)
    parser.add_argument("--response", type=Path)
    parser.add_argument("--fetch-request", action="store_true")
    args = parser.parse_args(argv)
    if args.fetch_request and (args.request is not None or args.response is not None):
        parser.error("Fetch uses only the published request digest, not input files.")
    if not args.fetch_request and args.response is None:
        parser.error("Deposit requires a response file.")
    try:
        request = (read_cli_input(args.request) if args.request is not None
                   else read_pickup(args.outbox, args.repo, args.request_sha256))
        result = request if args.fetch_request else queue_response(
            args.outbox, args.repo, request, args.request_sha256, read_cli_input(args.response))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
        parser.exit(1, "Local Maya handoff blocked: check the published request, exact digest, checkout, and private outbox.\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
