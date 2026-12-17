"""Read-only GitHub evidence admission for the Agents_365 Engineering Studio.

This gate requests review; it never approves, merges, deploys, changes checks,
or grants a worker permission to write. The caller must supply planned revision
pins from its own trusted work order, not from a model-written report.
"""
import argparse
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPO = "prasanthihomescapes-sys/Agents_365"
REPO_ID = 1475142217
ROOT = "https://api.github.com/repos/" + REPO
ACTIONS_APP_ID = 15368
REQUIRED = ("Agents365 release gate", "Agents365 meeting regression")
MAX_RESPONSE = 4 * 1024 * 1024


class EvidenceError(ValueError):
    """Redaction-safe input or transport failure."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def github_reader(token=None):
    """Fixed host, GET only, bounded replies; never forward tokens on redirects."""
    opener = build_opener(NoRedirect())
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "Agents365-Studio-Evidence"}
    if token:
        headers["Authorization"] = "Bearer " + token

    def read(path):
        try:
            request = Request(ROOT + path, headers=headers, method="GET")
            with opener.open(request, timeout=10) as reply:
                data = reply.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise EvidenceError("github_response_too_large")
            return json.loads(data)
        except (HTTPError, URLError, OSError, ValueError) as exc:
            if isinstance(exc, EvidenceError):
                raise
            raise EvidenceError("github_evidence_unavailable") from None

    return read


def sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def identity(pr):
    head, base = pr["head"], pr["base"]
    return (pr["number"], pr["state"], head["repo"]["id"], base["repo"]["id"],
            head["sha"], base["sha"], base["ref"], head["ref"], pr["draft"],
            pr["mergeable"], pr["merged"])


def assess(read, *, number, expected_head, expected_base, target):
    """Return a revision-bound observation and next action, never release authority."""
    receipt = {"version": "studio-github-evidence-v1", "repository": REPO,
               "pr": number, "expected_head": expected_head, "expected_base": expected_base,
               "target": target, "checks": [], "release_authorized": False,
               "review_authorized": False, "write_authorized": False}

    def result(state, action):
        return {**receipt, "state": state, "next_action": action}

    if (type(number) is not int or number <= 0 or not sha(expected_head)
            or not sha(expected_base) or target not in ("main", "feature/engineering-studio-self-build")):
        return result("INVALID_PLAN", "repair_planned_pins")

    try:
        path = f"/pulls/{number}"
        before = read(path)
        observed = identity(before)
        (pr_num, state, head_repo, base_repo, head, base, base_ref, head_ref,
         draft, mergeable, merged) = observed
        receipt.update(observed_head=head, observed_base=base, observed_target=base_ref)
        if (pr_num != number or head_repo != REPO_ID or base_repo != REPO_ID
                or (head, base, base_ref) != (expected_head, expected_base, target)
                or head_ref == target):
            return result("REVISION_CHANGED", "reconcile_and_replan")
        if state != "open" or merged is not False:
            return result("NOT_OPEN", "reconcile_task")
        if type(draft) is not bool:
            return result("EVIDENCE_UNKNOWN", "retry_observation")
        if mergeable is False:
            return result("CONFLICT", "prepare_isolated_integration")
        if mergeable is not True:
            return result("EVIDENCE_UNKNOWN", "retry_observation")

        comparison = read(f"/compare/{expected_base}...{expected_head}?per_page=1")
        if comparison["status"] != "ahead" or comparison["behind_by"] != 0:
            return result("BASE_DRIFT", "integrate_target_and_retest")

        page = read(f"/commits/{expected_head}/check-runs?filter=latest&per_page=100")
        checks = page["check_runs"]
        if (not isinstance(checks, list) or type(page["total_count"]) is not int
                or page["total_count"] != len(checks) or len(checks) > 100):
            return result("EVIDENCE_UNKNOWN", "retry_complete_check_inventory")
        failure = pending = False
        for name in REQUIRED:
            trusted = [c for c in checks if c.get("name") == name
                       and c.get("head_sha") == expected_head
                       and isinstance(c.get("app"), dict) and c["app"].get("id") == ACTIONS_APP_ID]
            entries = [{"id": c["id"], "status": c["status"], "conclusion": c["conclusion"]}
                       for c in trusted]
            receipt["checks"].append({"name": name, "runs": entries})
            if any(type(c["id"]) is not int or c["id"] <= 0 for c in entries):
                return result("EVIDENCE_UNKNOWN", "retry_observation")
            if not entries or any(c["status"] != "completed" for c in entries):
                pending = True
            if any(c["status"] == "completed" and c["conclusion"] != "success" for c in entries):
                failure = True

        # Do not issue a green receipt after a PR moved while checks were read.
        if identity(read(path)) != observed:
            return result("REVISION_CHANGED", "reconcile_and_replan")
        if failure:
            return result("CI_NOT_GREEN", "investigate_required_check")
        if pending:
            return result("CI_PENDING", "schedule_bounded_recheck")
        return result("HEAD_CHECKS_GREEN", "request_independent_review")
    except (EvidenceError, KeyError, IndexError, TypeError, AttributeError, ValueError):
        return result("EVIDENCE_UNKNOWN", "retry_observation")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--target", required=True,
                        choices=("main", "feature/engineering-studio-self-build"))
    args = parser.parse_args(argv)
    receipt = assess(github_reader(os.environ.get("GITHUB_TOKEN")),
                     number=args.pr, expected_head=args.head, expected_base=args.base, target=args.target)
    print(json.dumps(receipt, sort_keys=True))
    return 0 if receipt["state"] == "HEAD_CHECKS_GREEN" else 1


if __name__ == "__main__":
    raise SystemExit(main())
