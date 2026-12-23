"""Self-hosted Ollama dogfooding runner with continuous read-only repo polling.

Draft-only authority:
- Never auto-approves tasks (all passing tasks remain in `review` state).
- Never commits, pushes, or writes files inside the repository working tree.
- Persists separate `studio/state.db`, `personal/state.db`, and `business/state.db` outside the repo.
- Executes all 15 Engineering Studio roles (`studio-v2`) and all 6 domain agents (`executive-operations` with `demo=False` via fixed loopback Ollama).
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

_ORCH_DIR = Path(__file__).resolve().parent
if str(_ORCH_DIR) not in sys.path:
    sys.path.insert(0, str(_ORCH_DIR))

from core import Orchestrator, fingerprint  # noqa: E402
from engineering_roles import (  # noqa: E402
    CATALOG as STUDIO_CATALOG,
    ROLES as STUDIO_ROLES,
    VERSION as STUDIO_VERSION,
    studio_registry,
)
from repo_signals import (  # noqa: E402
    DEFAULT_MODEL,
    build_domain_signals,
    build_studio_request,
    fetch_open_pull_requests,
    git_read,
)
from review_bundle import write_review_bundle  # noqa: E402
from signal_bus import Client  # noqa: E402

OLLAMA_UNAVAILABLE_ERROR = "Local Ollama is unavailable. Start Ollama and pull the selected model."
CLOUD_MODEL_ERROR = "Cloud or remote Ollama model tags are not allowed. Use a local model tag."
SIX_AGENTS = (
    "life-management",
    "personal-finance",
    "learning-growth",
    "executive-operations",
    "business-growth",
    "business-operations",
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def default_state_root():
    """Return a default state directory strictly outside /app and the repo tree."""
    return Path(tempfile.gettempdir()) / "agents365-dogfood"


def ensure_outside_repo(path, repo_path):
    """Reject state or report directories placed inside the repository working tree."""
    resolved = Path(path).resolve()
    repo_resolved = Path(repo_path).resolve()
    try:
        resolved.relative_to(repo_resolved)
    except ValueError:
        return resolved
    raise ValueError(
        f"State/report directory {resolved} must live outside repository working tree {repo_resolved}"
    )


def require_local_model(model):
    """Reject cloud-tagged or remote model identifiers so execution stays local."""
    tag = (model or "").strip()
    lowered = tag.lower()
    if not tag or "://" in tag or "/" in tag or lowered.startswith("cloud"):
        raise ValueError(CLOUD_MODEL_ERROR)
    for part in lowered.split(":"):
        if part == "cloud" or part.endswith("-cloud"):
            raise ValueError(CLOUD_MODEL_ERROR)
    return tag


def check_ollama_loopback(timeout=2.0):
    """Check fixed loopback Ollama availability without proxies or redirects."""
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    req = Request("http://127.0.0.1:11434/api/tags", method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            resp.read(65_536)
        return True, None
    except (URLError, TimeoutError, OSError):
        return False, OLLAMA_UNAVAILABLE_ERROR


def read_only_git_fetch(repo_path):
    """Perform a read-only git fetch when remotes exist; never mutates working tree."""
    remotes = git_read(repo_path, "remote").strip().splitlines()
    if not remotes:
        return False
    subprocess.run(
        ["git", "fetch", "--no-tags", "--quiet"],
        cwd=str(repo_path),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return True


def discover_targets(repo_path, ref="HEAD", do_fetch=True, github_repo=None, pr_refs=None):
    """Discover commit SHAs to dogfood from local git refs and optional read-only GitHub PRs."""
    if do_fetch:
        read_only_git_fetch(repo_path)
    pr_summaries = fetch_open_pull_requests(github_repo) if github_repo else []
    targets = []
    seen_refs = set()
    for candidate_ref in [ref, *(pr_refs or [])]:
        if candidate_ref in seen_refs:
            continue
        seen_refs.add(candidate_ref)
        sha = git_read(repo_path, "rev-parse", candidate_ref).strip()
        targets.append({"ref": candidate_ref, "sha": sha, "pr_summaries": pr_summaries})
    return targets


def _drain_tasks(orchestrator, task_ids, max_steps=32):
    """Drain queued tasks (including bounded retries) until no target task is queued."""
    target_set = set(task_ids)
    steps = 0
    while steps < max_steps:
        pending = [
            tid for tid in target_set
            if (orchestrator.get(tid) or {}).get("status") == "queued"
        ]
        if not pending:
            break
        ran = orchestrator.run_one()
        if ran is None:
            break
        steps += 1


def _run_studio_roles(db_root, client_id, request, occurrence, version=STUDIO_VERSION):
    """Execute all 15 Engineering Studio roles (`studio-v2`) sequentially in studio/state.db.

    Leaves every role task in `review` state (draft-only; never auto-approved).
    """
    job = fingerprint([version, request, False])
    control = Orchestrator(Path(db_root) / "studio" / "state.db", client_id, studio_registry(version))
    try:
        previous = []
        studio_summary = {}
        for role in STUDIO_ROLES:
            kind = f"studio.{role}"
            payload = {
                "job": job,
                "request": request,
                "sample": False,
                "fixture_digest": None,
                "previous": previous.copy(),
            }
            idem = f"repo-dogfood:{occurrence}:{kind}"
            task_id = control.submit(kind, payload, idem)
            _drain_tasks(control, [task_id])
            row = control.get(task_id)
            evaluation = json.loads(row["evaluation"]) if row["evaluation"] else None
            output = json.loads(row["output"]) if row["output"] else None
            receipt_sha256 = fingerprint(
                {
                    "task": task_id,
                    "role": role,
                    "contract": row["agent"] or f"{kind}@1",
                    "rule_version": version,
                    "input_digest": fingerprint(payload),
                    "output_digest": fingerprint(output) if output is not None else None,
                    "prior_receipts": payload["previous"],
                }
            )
            previous.append(receipt_sha256)
            studio_summary[role] = {
                "role": role,
                "title": STUDIO_CATALOG[role],
                "domain": "studio",
                "contract": row["agent"] or f"{kind}@1",
                "task_id": task_id,
                "status": row["status"],
                "role_status": (output or {}).get("status"),
                "attempts": row["attempts"],
                "elapsed_ms": row["elapsed_ms"],
                "error": row["error"],
                "evaluation": evaluation,
                "output": output,
                "receipt_sha256": receipt_sha256,
            }
        return job, studio_summary
    finally:
        control.db.close()


def run_dogfood_once(
    repo_path,
    state_root,
    client_id="dogfood-owner",
    ref="HEAD",
    model=DEFAULT_MODEL,
    as_of=None,
    occurrence_suffix="",
    pr_summaries=None,
    report_dir=None,
):
    """Execute all 15 Engineering Studio roles (`studio-v2`) and all 6 domain agents.

    Leaves all passing tasks in `review` state for explicit owner CLI approval.
    """
    repo = Path(repo_path).resolve()
    root = ensure_outside_repo(state_root, repo)
    model = require_local_model(model)
    db_root = root / "db"
    started_utc = datetime.now(timezone.utc).isoformat()

    signals, metadata = build_domain_signals(
        repo_path=repo,
        ref=ref,
        as_of=as_of,
        model=model,
        pr_summaries=pr_summaries,
    )
    studio_request = build_studio_request(
        repo_path=repo,
        ref=ref,
        pr_summaries=pr_summaries,
    )
    occurrence = f"{metadata['commit_sha'][:12]}{occurrence_suffix}"

    os.umask(0o077)
    studio_job_id, studio_summary = _run_studio_roles(
        db_root=db_root,
        client_id=client_id,
        request=studio_request,
        occurrence=occurrence,
        version=STUDIO_VERSION,
    )

    client = Client(db_root, client_id, "enterprise")
    try:
        client.recover()
        task_map = {}
        domain_task_ids = {"personal": [], "business": []}
        for agent_name in SIX_AGENTS:
            domain, kind, payload = signals[agent_name]
            task_id = client.publish(domain, "repo-dogfood", occurrence, kind, payload)
            task_map[agent_name] = (domain, task_id)
            domain_task_ids[domain].append(task_id)

        for domain in ("personal", "business"):
            _drain_tasks(client.domains[domain], domain_task_ids[domain])

        agents_summary = {}
        for agent_name in SIX_AGENTS:
            domain, task_id = task_map[agent_name]
            row = client.domains[domain].get(task_id)
            evaluation = json.loads(row["evaluation"]) if row["evaluation"] else None
            output = json.loads(row["output"]) if row["output"] else None
            diagnostic_error = None
            if (
                agent_name == "executive-operations"
                and row["status"] == "failed"
                and row["error"] == "AdapterFailure"
            ):
                ok, err_msg = check_ollama_loopback()
                if not ok:
                    diagnostic_error = err_msg

            review_commands = None
            if row["status"] == "review":
                prefix = (
                    f"python client_cli.py --root {db_root} --client {client_id} "
                    f"--edition enterprise review {domain} {task_id} --owner <owner>"
                )
                review_commands = {
                    "accept": f"{prefix} --accept",
                    "reject": f"{prefix} --no-accept",
                }

            agents_summary[agent_name] = {
                "domain": domain,
                "task_id": task_id,
                "status": row["status"],
                "attempts": row["attempts"],
                "elapsed_ms": row["elapsed_ms"],
                "error": row["error"],
                "diagnostic_error": diagnostic_error,
                "evaluation": evaluation,
                "output": output,
                "review_commands": review_commands,
            }
    finally:
        client.close()

    finished_utc = datetime.now(timezone.utc).isoformat()
    counts = {
        "total": len(SIX_AGENTS),
        "review": sum(1 for a in agents_summary.values() if a["status"] == "review"),
        "blocked": sum(1 for a in agents_summary.values() if a["status"] == "blocked"),
        "failed": sum(1 for a in agents_summary.values() if a["status"] == "failed"),
        "rubric_passed": sum(
            1 for a in agents_summary.values()
            if (a["evaluation"] or {}).get("passed") is True
        ),
    }
    studio_counts = {
        "version": STUDIO_VERSION,
        "total": len(STUDIO_ROLES),
        "review": sum(1 for r in studio_summary.values() if r["status"] == "review"),
        "blocked": sum(1 for r in studio_summary.values() if r["status"] == "blocked"),
        "failed": sum(1 for r in studio_summary.values() if r["status"] == "failed"),
        "rubric_passed": sum(
            1 for r in studio_summary.values()
            if (r["evaluation"] or {}).get("passed") is True
        ),
    }

    summary = {
        "client": client_id,
        "db_root": str(db_root),
        "started_utc": started_utc,
        "finished_utc": finished_utc,
        "occurrence": occurrence,
        "metadata": metadata,
        "studio_job_id": studio_job_id,
        "studio_request": studio_request,
        "studio_counts": studio_counts,
        "studio_roles": studio_summary,
        "counts": counts,
        "agents": agents_summary,
    }

    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bundle_dir = (
        ensure_outside_repo(report_dir, repo)
        if report_dir
        else root / "reports" / f"{ts_slug}_{metadata['short_sha']}"
    )
    summary["bundle_paths"] = write_review_bundle(bundle_dir, summary)
    return summary


def _load_poll_state(path):
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_poll_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def poll_once(
    repo_path,
    state_root,
    client_id="dogfood-owner",
    ref="HEAD",
    model=DEFAULT_MODEL,
    do_fetch=True,
    github_repo=None,
    pr_refs=None,
    force=False,
):
    """Run one polling cycle; triggers dogfooding only for unseen commit SHAs (or force=True)."""
    repo = Path(repo_path).resolve()
    root = ensure_outside_repo(state_root, repo)
    state_file = root / "poll_state.json"
    state = _load_poll_state(state_file)
    targets = discover_targets(
        repo,
        ref=ref,
        do_fetch=do_fetch,
        github_repo=github_repo,
        pr_refs=pr_refs,
    )
    runs = []
    for target in targets:
        key = target["ref"]
        sha = target["sha"]
        if not force and state.get(key) == sha:
            continue
        suffix = f"-{int(time.time())}" if force and state.get(key) == sha else ""
        result = run_dogfood_once(
            repo_path=repo,
            state_root=root,
            client_id=client_id,
            ref=key,
            model=model,
            occurrence_suffix=suffix,
            pr_summaries=target["pr_summaries"],
        )
        if _run_complete(result):
            state[key] = sha
            _save_poll_state(state_file, state)
        runs.append(result)
    return runs


def _run_complete(result):
    studio = result.get("studio_counts") or {}
    if studio.get("review") != studio.get("total") or studio.get("failed"):
        return False
    executive = (result.get("agents") or {}).get("executive-operations") or {}
    return executive.get("status") != "failed"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Self-hosted Ollama dogfooding runner with continuous read-only repo polling."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Path to local Agents_365 git repository (read-only).",
    )
    parser.add_argument(
        "--state-root",
        type=Path,
        default=default_state_root(),
        help="Persistent directory outside the repository for separate domain DBs and review bundles.",
    )
    parser.add_argument("--client", default="dogfood-owner", help="Client audit identity.")
    parser.add_argument("--ref", default="HEAD", help="Git ref to poll (e.g. HEAD, origin/main).")
    parser.add_argument("--pr-ref", action="append", default=[], help="Additional git ref(s) for tracked PRs.")
    parser.add_argument("--github-repo", default=None, help="Optional owner/repo for read-only open PR summaries.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local Ollama model tag (default: qwen2.5:3b). Cloud tags are rejected.")
    parser.add_argument("--once", action="store_true", help="Run a single poll cycle and exit.")
    parser.add_argument("--force", action="store_true", help="Run even if the current commit SHA was already processed.")
    parser.add_argument("--no-fetch", action="store_true", help="Skip git fetch (inspect local refs only).")
    parser.add_argument("--poll-seconds", type=int, default=60, help="Polling interval in seconds.")
    parser.add_argument("--max-cycles", type=int, default=0, help="Stop after N poll cycles (0 = run forever).")
    args = parser.parse_args(argv)

    cycles = 0
    while True:
        cycles += 1
        runs = poll_once(
            repo_path=args.repo,
            state_root=args.state_root,
            client_id=args.client,
            ref=args.ref,
            model=args.model,
            do_fetch=not args.no_fetch,
            github_repo=args.github_repo,
            pr_refs=args.pr_ref,
            force=args.force,
        )
        print(
            json.dumps(
                {
                    "cycle": cycles,
                    "runs_triggered": len(runs),
                    "runs": [
                        {
                            "commit": r["metadata"]["commit_sha"],
                            "model": r["metadata"]["model"],
                            "studio_counts": r["studio_counts"],
                            "counts": r["counts"],
                            "bundle_paths": r["bundle_paths"],
                        }
                        for r in runs
                    ],
                },
                indent=2,
            ),
            flush=True,
        )
        if args.once or (args.max_cycles > 0 and cycles >= args.max_cycles):
            break
        time.sleep(max(1, args.poll_seconds))


if __name__ == "__main__":
    main()
