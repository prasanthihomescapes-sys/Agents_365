"""Run the fixed offline literal skill on one explicitly approved Studio edit."""
from core import fingerprint
from studio_literal_builder import LiteralBlocked, LiteralBuilder, SKILL, edit_plan
from studio_maya_bridge import make_request, make_response
from studio_maya_inbox import queue_response, require_live_request


def run_literal_worker(outbox, repo, packet, order, child, order_pin, child_pin, request, edit):
    """Author a draft into the local outbox without staging, execution or release."""
    expected = make_request(repo, packet, order, child, order_pin, child_pin)
    if expected != request:
        raise LiteralBlocked("Local worker did not receive the current approved request.")
    request_pin = fingerprint(expected)
    require_live_request(repo, expected, request_pin)
    contract = child["contract"]
    plan = edit_plan(edit, contract)
    patch = LiteralBuilder(repo, contract, edit).propose(expected)
    response = make_response(expected, patch.decode("utf-8"))
    deposit = queue_response(outbox, repo, expected, request_pin, response)
    return {**deposit, "worker_skill": SKILL, "edit_plan_sha256": fingerprint(plan),
            "patch_sha256": response["patch_sha256"], "provider_called": False}
