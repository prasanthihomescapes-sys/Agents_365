"""Read-only repository artifact parser, 15-role Studio intake builder, and six-domain signal builder."""
from datetime import date, datetime, timedelta, timezone
import json
import re
import subprocess
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from engineering_roles import CATALOG as STUDIO_CATALOG, DATA_TYPE as STUDIO_DATA_TYPE, ROLES as STUDIO_ROLES

DEFAULT_MODEL = "qwen2.5:3b"
MAX_TRANSCRIPT_CHARS = 24000


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def git_read(repo_path, *args):
    """Run a strictly read-only git inspection command."""
    allowed = {"rev-parse", "log", "show", "status", "remote", "for-each-ref"}
    if not args or args[0] not in allowed:
        raise ValueError(f"Unsupported read-only git command: {args[:1]}")
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_path),
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return proc.stdout


def _read_repo_file(repo_path, ref, rel_path):
    try:
        return git_read(repo_path, "show", f"{ref}:{rel_path}")
    except subprocess.CalledProcessError:
        disk = Path(repo_path) / rel_path
        return disk.read_text(encoding="utf-8") if disk.is_file() else ""


def recent_commits(repo_path, ref="HEAD", limit=8):
    raw = git_read(
        repo_path,
        "log",
        f"-n{limit}",
        "--format=%H%x1f%cI%x1f%an%x1f%s",
        ref,
    ).strip()
    commits = []
    for line in raw.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 4:
            continue
        sha, committed_iso, author, subject = parts
        commits.append(
            {
                "sha": sha.strip(),
                "short_sha": sha.strip()[:7],
                "date": committed_iso.strip()[:10],
                "committed_iso": committed_iso.strip(),
                "author": author.strip(),
                "subject": subject.strip(),
            }
        )
    return commits


def parse_decisions(text):
    rows = []
    for line in text.splitlines():
        m = re.match(r"^\|\s*(ADR-\d+)\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*([^|]+)\|\s*([^|]+)\|", line)
        if not m:
            continue
        adr_id, dt, decision, rationale, status = [x.strip() for x in m.groups()]
        low = status.lower()
        if "superseded" in low or "rejected" in low:
            stage = "lost"
        elif "pending" in low or "proposed" in low or "candidate" in low or "partial" in low:
            stage = "open"
        else:
            stage = "won"
        rows.append(
            {
                "id": adr_id,
                "date": dt,
                "decision": decision,
                "rationale": rationale,
                "status": status,
                "stage": stage,
            }
        )
    return rows


def parse_checkpoints(text):
    checkpoints = []
    for line in text.splitlines():
        m = re.match(r"^\|\s*(CP-\d+)\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*([^|]+)\|", line)
        if m:
            cp_id, ts, evidence, assessment = [x.strip() for x in m.groups()]
            sha_match = re.search(r"\b([0-9a-f]{7,40})\b", evidence)
            checkpoints.append(
                {
                    "id": cp_id,
                    "timestamp": ts,
                    "sha": sha_match.group(1) if sha_match else "",
                    "summary": assessment,
                    "passed": "failure" not in assessment.lower() and "not releasable" not in assessment.lower(),
                }
            )
    sections = re.split(r"(?m)^##\s+(CP-\d+)\s*[—-]\s*", text)
    for i in range(1, len(sections), 2):
        cp_id = sections[i].strip()
        body = sections[i + 1].strip() if i + 1 < len(sections) else ""
        first_line = body.splitlines()[0].strip() if body else ""
        sha_match = re.search(r"\b([0-9a-f]{40})\b", body)
        checkpoints.append(
            {
                "id": cp_id,
                "timestamp": first_line,
                "sha": sha_match.group(1) if sha_match else "",
                "summary": " ".join(body.splitlines()[1:]).strip() or first_line,
                "passed": "failed" not in body.lower(),
            }
        )
    return checkpoints


def parse_learning_kb(text):
    entries = []
    sections = re.split(r"(?m)^##\s+(KB-\d+)\s*[—-]\s*", text)
    for i in range(1, len(sections), 2):
        kb_id = sections[i].strip()
        body = sections[i + 1].strip() if i + 1 < len(sections) else ""
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        header = lines[0] if lines else kb_id
        detail = " ".join(lines[1:]) if len(lines) > 1 else header
        low = detail.lower()
        open_markers = ("remain", "pending", "blocker", "not asserted", "verify", "later change")
        done = not any(marker in low for marker in open_markers)
        entries.append({"id": kb_id, "title": header, "detail": detail, "done": done})
    return entries


def fetch_open_pull_requests(github_repo, timeout=10):
    """Fetch open PR summaries via read-only GitHub REST API (no writes)."""
    if not github_repo or "/" not in github_repo:
        return []
    url = f"https://api.github.com/repos/{github_repo}/pulls?state=open&per_page=10"
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    req = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "agents365-dogfood-runner",
        },
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(250_001)
        if len(raw) > 250_000:
            return []
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, list):
            return []
        summaries = []
        for pr in data:
            if not isinstance(pr, dict) or "number" not in pr:
                continue
            head = pr.get("head") or {}
            user = pr.get("user") or {}
            summaries.append(
                {
                    "number": int(pr["number"]),
                    "title": str(pr.get("title", "")).strip(),
                    "sha": str(head.get("sha", "")).strip(),
                    "ref": str(head.get("ref", "")).strip(),
                    "author": str(user.get("login", "contributor")).strip(),
                    "state": str(pr.get("state", "open")).strip(),
                }
            )
        return summaries
    except (URLError, TimeoutError, OSError, ValueError, KeyError):
        return []


def _unique_by_id(items):
    seen = set()
    unique = []
    for item in items:
        item_id = str(item["id"])[:128]
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        unique.append({**item, "id": item_id})
    return unique


def _build_transcript(ref, commits, decisions, checkpoints, kbs, pr_summaries, as_of, model):
    head = commits[0] if commits else {"short_sha": "unknown", "author": "Maintainer", "subject": "Repository update"}
    latest_cp = checkpoints[-1] if checkpoints else {"id": "CP-000", "sha": ""}
    approved = [d for d in decisions if d["stage"] == "won"]
    pending = [d for d in decisions if d["stage"] == "open"]
    open_kbs = [k for k in kbs if not k["done"]]
    due_next = (date.fromisoformat(as_of) + timedelta(days=2)).isoformat()

    lines = [
        f"Maintainer: We approved {len(approved)} architecture decisions including {approved[0]['id']} ({approved[0]['decision']})."
        if approved
        else "Maintainer: We approved the draft-only governance baseline for Agents_365.",
        f"Release: I will verify commit {head['short_sha']} ({head['subject']}) on {ref} using Ollama model {model} by {as_of}.",
        f"Owner: I will review the draft checkpoint update after {latest_cp['id']} for commit {head['short_sha']} by {due_next}.",
    ]
    if pending:
        lead_adr = pending[-1]
        lines.append(
            f"Governance: We still need to confirm owner activation for {lead_adr['id']} ({lead_adr['decision']})."
        )
    elif open_kbs:
        lines.append(
            f"Engineering: We still need to resolve {open_kbs[0]['id']} ({open_kbs[0]['title']})."
        )
    else:
        lines.append("Engineering: We still need to confirm production runtime deployment SHA.")

    for pr in (pr_summaries or [])[:3]:
        lines.append(
            f"Reviewer: I will inspect pull request #{pr['number']} ({pr['title']}) by {due_next}."
        )

    transcript = "\n".join(lines).strip()
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        transcript = transcript[:MAX_TRANSCRIPT_CHARS].rstrip()
    return transcript


def build_domain_signals(repo_path, ref="HEAD", as_of=None, model=DEFAULT_MODEL, pr_summaries=None):
    """Inspect real repository artifacts and build valid payloads for all six agents."""
    repo = Path(repo_path).resolve()
    as_of_date = date.fromisoformat(as_of) if as_of else datetime.now(timezone.utc).date()
    as_of_str = as_of_date.isoformat()

    commit_sha = git_read(repo, "rev-parse", ref).strip()
    commits = recent_commits(repo, ref=commit_sha, limit=8)
    decisions = parse_decisions(_read_repo_file(repo, commit_sha, "docs/engineering/DECISIONS.md"))
    checkpoints = parse_checkpoints(_read_repo_file(repo, commit_sha, "docs/engineering/CHECKPOINTS.md"))
    kbs = parse_learning_kb(_read_repo_file(repo, commit_sha, "docs/engineering/LEARNING_KB.md"))
    prs = list(pr_summaries or [])

    # 1. life-management (personal / life.reminders)
    life_tasks = []
    for idx, adr in enumerate(decisions[-5:]):
        due = (as_of_date + timedelta(days=idx + 1)).isoformat()
        life_tasks.append(
            {
                "id": f"adr-review-{adr['id'].lower()}",
                "category": "renewal",
                "due": due,
                "lead_days": 5,
                "done": adr["stage"] == "won",
            }
        )
    if commits:
        life_tasks.append(
            {
                "id": f"checkpoint-{commits[0]['short_sha']}",
                "category": "other",
                "due": as_of_str,
                "lead_days": 2,
                "done": any(cp["sha"] and commits[0]["sha"].startswith(cp["sha"][:7]) for cp in checkpoints),
            }
        )
    for pr in prs[:5]:
        life_tasks.append(
            {
                "id": f"pr-review-{pr['number']}",
                "category": "other",
                "due": (as_of_date + timedelta(days=1)).isoformat(),
                "lead_days": 3,
                "done": False,
            }
        )
    life_payload = {"as_of": as_of_str, "tasks": _unique_by_id(life_tasks)}

    # 2. personal-finance (personal / finance.summary)
    # Deterministic minor-unit local verification compute/effort ledger (USD cents).
    expenses = [
        {"id": f"commit-{c['short_sha']}", "amount_minor": 150 + (len(c["subject"]) % 100)}
        for c in commits[:6]
    ]
    for pr in prs[:4]:
        expenses.append({"id": f"pr-{pr['number']}", "amount_minor": 200})
    if not expenses:
        expenses.append({"id": "baseline-verification", "amount_minor": 100})
    finance_payload = {
        "currency": "USD",
        "budget_minor": 10000,
        "expenses": _unique_by_id(expenses),
    }

    # 3. learning-growth (personal / learning.progress)
    modules = [{"id": k["id"], "done": bool(k["done"])} for k in kbs]
    if not modules:
        modules = [{"id": f"commit-{commit_sha[:7]}", "done": False}]
    learning_payload = {"modules": _unique_by_id(modules)}

    # 4. executive-operations (business / executive.meeting, demo=False)
    transcript = _build_transcript(ref, commits, decisions, checkpoints, kbs, prs, as_of_str, model)
    executive_payload = {
        "transcript": transcript,
        "demo": False,
        "as_of": as_of_str,
        "model": model,
    }

    # 5. business-growth (business / growth.pipeline)
    leads = [
        {
            "id": d["id"],
            "stage": d["stage"],
            "followup_due": d["stage"] == "open",
        }
        for d in decisions
    ]
    for pr in prs[:5]:
        leads.append({"id": f"PR-{pr['number']}", "stage": "open", "followup_due": True})
    if not leads:
        leads.append({"id": f"COMMIT-{commit_sha[:7]}", "stage": "open", "followup_due": True})
    growth_payload = {"leads": _unique_by_id(leads)}

    # 6. business-operations (business / operations.variance)
    projects = []
    for idx, cp in enumerate(checkpoints[-5:], start=1):
        projects.append(
            {
                "id": cp["id"],
                "planned_days": idx,
                "actual_days": idx if cp["passed"] else idx + 1,
                "planned_cost_minor": idx * 1000,
                "actual_cost_minor": idx * 1000 if cp["passed"] else idx * 1000 + 250,
            }
        )
    unrecorded = [
        c for c in commits
        if not any(cp["sha"] and c["sha"].startswith(cp["sha"][:7]) for cp in checkpoints)
    ]
    projects.append(
        {
            "id": f"candidate-{commit_sha[:7]}",
            "planned_days": 1,
            "actual_days": max(1, len(unrecorded)),
            "planned_cost_minor": 1000,
            "actual_cost_minor": 1000 + max(0, len(unrecorded) - 1) * 150,
        }
    )
    operations_payload = {"currency": "USD", "projects": _unique_by_id(projects)}

    signals = {
        "life-management": ("personal", "life.reminders", life_payload),
        "personal-finance": ("personal", "finance.summary", finance_payload),
        "learning-growth": ("personal", "learning.progress", learning_payload),
        "executive-operations": ("business", "executive.meeting", executive_payload),
        "business-growth": ("business", "growth.pipeline", growth_payload),
        "business-operations": ("business", "operations.variance", operations_payload),
    }
    metadata = {
        "repo": str(repo),
        "ref": ref,
        "commit_sha": commit_sha,
        "short_sha": commit_sha[:7],
        "as_of": as_of_str,
        "model": model,
        "commit_subject": commits[0]["subject"] if commits else "",
        "commit_author": commits[0]["author"] if commits else "",
        "commit_date": commits[0]["committed_iso"] if commits else "",
        "adr_count": len(decisions),
        "checkpoint_count": len(checkpoints),
        "kb_count": len(kbs),
        "pr_count": len(prs),
        "studio_role_count": len(STUDIO_ROLES),
        "studio_roles": list(STUDIO_ROLES),
    }
    return signals, metadata


def build_studio_request(repo_path, ref="HEAD", pr_summaries=None):
    """Build a schema-valid Engineering Studio (`studio-v2`) intake request from real repo state."""
    repo = Path(repo_path).resolve()
    commit_sha = git_read(repo, "rev-parse", ref).strip()
    short_sha = commit_sha[:7]
    commits = recent_commits(repo, ref=commit_sha, limit=5)
    decisions = parse_decisions(_read_repo_file(repo, commit_sha, "docs/engineering/DECISIONS.md"))
    checkpoints = parse_checkpoints(_read_repo_file(repo, commit_sha, "docs/engineering/CHECKPOINTS.md"))
    kbs = parse_learning_kb(_read_repo_file(repo, commit_sha, "docs/engineering/LEARNING_KB.md"))
    prs = list(pr_summaries or [])

    subject = (commits[0]["subject"] if commits else "Repository verification").strip()
    name = f"Dogfood {short_sha}: {subject}"[:100].strip()
    goal = (
        f"Verify candidate commit {commit_sha} on {ref} across all {len(STUDIO_ROLES)} "
        f"Engineering Studio roles ({', '.join(STUDIO_ROLES)}) in draft-only mode."
    )[:2000]

    raw_criteria = [
        f"Verify commit {short_sha} ({subject[:160]}) without mutating the repository working tree",
        f"Produce traceable draft artifacts for all {len(STUDIO_ROLES)} Engineering Studio roles",
    ]
    if decisions:
        latest_adr = decisions[-1]
        raw_criteria.append(
            f"Align with {latest_adr['id']} ({latest_adr['decision'][:150]})"
        )
    if checkpoints:
        latest_cp = checkpoints[-1]
        raw_criteria.append(
            f"Draft checkpoint follow-up after {latest_cp['id']} with exact commit SHA {short_sha}"
        )
    if kbs:
        raw_criteria.append(
            f"Cross-check learning record {kbs[0]['id']} ({kbs[0]['title'][:150]})"
        )
    for pr in prs[:2]:
        raw_criteria.append(
            f"Review open PR #{pr['number']} ({str(pr.get('title', ''))[:150]})"
        )

    criteria = []
    seen = set()
    for item in raw_criteria:
        cleaned = item.strip()[:240]
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            criteria.append(cleaned)
        if len(criteria) >= 8:
            break

    constraints = (
        "Draft-only local verification; keep all state outside the repository; "
        "do not auto-approve, commit, push, or release."
    )[:600]

    return {
        "name": name,
        "work_type": "Maintenance",
        "goal": goal,
        "criteria": criteria,
        "constraints": constraints,
        "data_class": STUDIO_DATA_TYPE[0],
    }
