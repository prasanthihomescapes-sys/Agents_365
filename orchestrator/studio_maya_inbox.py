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


def save_resume(root, packet, handoff, scope, order):
    """Explicit opt-in: atomically save an exact request and its non-sensitive brief."""
    brief = plain_brief(packet["request"])
    record = exact_record(packet, handoff, scope, order)
    ticket = {"version": RESUME_VERSION, "scope_sha256": fingerprint(scope),
              "brief": brief, "record": record}
    sealed = {"ticket": ticket, "ticket_sha256": fingerprint(ticket)}
    store_immutable(root, scope[0], resume_name(fingerprint(record["request"])), sealed, queue=True)
    return record


def check_resume(ticket, pin):
    if (not isinstance(ticket, dict)
            or set(ticket) != {"version", "scope_sha256", "brief", "record"}
            or ticket["version"] != RESUME_VERSION or not is_digest(ticket["scope_sha256"])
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
    return ticket


def list_work_queue(root, scope):
    """Return only explicitly queued metadata for this checkout and allowed paths."""
    entries = []
    invalid = 0
    with private_directory(root, scope[0]):
        try:
            with private_directory(root, scope[0], queue=True) as fd, os.scandir(fd) as files:
                names = [item.name for item in islice(files, QUEUE_LIMIT + 1)]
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
            entries.append({"request_sha256": pin, "title": ticket["brief"]["name"],
                            "created_at": created, "expires_at": expires,
                            "status": "expired" if now >= expires else
                                      "not_yet_active" if now < created else "saved"})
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
