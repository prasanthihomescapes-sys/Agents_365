"""Run the fixed offline literal skill on one explicitly approved Studio edit."""
from pathlib import Path

from core import fingerprint
from studio_literal_builder import LiteralBlocked, LiteralBuilder, edit_plan
from studio_maya_bridge import make_request, make_response
from studio_maya_inbox import check_queue_request, require_live_request, save_worker_draft, worker_draft, worker_receipt


def run_literal_worker(outbox, repo, packet, order, child, order_pin, child_pin, request, edit, *, queue_required=False):
    """Author a draft into the local outbox without staging, execution or release."""
    expected = make_request(repo, packet, order, child, order_pin, child_pin)
    if expected != request:
        raise LiteralBlocked("Local worker did not receive the current approved request.")
    request_pin = fingerprint(expected)
    require_live_request(repo, expected, request_pin)
    scope = (str(Path(repo).resolve()), tuple(expected["context"]["authority"]["allow_paths"]))
    check_queue_request(outbox, scope, request_pin, required=queue_required)
    return author_literal(outbox, repo, expected, edit)


def author_literal(outbox, repo, expected, edit):
    """Pure scoped authoring after the caller verifies request and queue authority."""
    contract = {"context": expected["context"]}
    plan = edit_plan(edit, contract)
    try:
        prior = worker_draft(outbox, repo, expected)
    except FileNotFoundError:
        pass
    else:
        if prior["plan"] != plan:
            raise LiteralBlocked("This request already has a draft for a different edit.")
        return worker_receipt(prior, reused=True)
    patch = LiteralBuilder(repo, contract, edit).propose(expected)
    response = make_response(expected, patch.decode("utf-8"))
    return save_worker_draft(outbox, repo, expected, plan, response)


def recover_literal_worker(outbox, repo, request):
    """Return only safe evidence about a saved draft, without calling the worker."""
    return worker_receipt(worker_draft(outbox, repo, request), reused=True)
