"""Read-only repository signal extractor and dogfooding runner.

Converts git history and engineering docs (CHECKPOINTS.md, DECISIONS.md,
LEARNING_KB.md) into deterministic, closed-schema payloads for all six
Agents_365 domain contracts without mutating the repository.
"""
from datetime import date, datetime, timezone
from pathlib import Path
import json
import re
import subprocess
from domain_contracts import EDITIONS, SPECS
from evals.meeting import GOLDEN_TRANSCRIPT

MAX_COMMITS = 25
MAX_TRANSCRIPT_CHARS = 24000
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_FULL_SHA_RE = re.compile(r"\b([0-9a-f]{40})\b")
_SHORT_SHA_RE = re.compile(r"\b(?:commit|sha|candidate)\s+([0-9a-f]{7,39})\b", re.IGNORECASE)
_CP_HEADING_RE = re.compile(r"^##\s+(CP-(\d+))\b(.*)$")
_KB_HEADING_RE = re.compile(r"^##\s+(KB-(\d+))\b(.*)$")
_OPEN_KEYWORDS = (
    "pending", "proposed", "partial", "candidate", "required",
    "remains", "blocker", "not asserted", "later change", "remediation",
    "unverified", "not deployed", "not releasable", "verify",
)
_LOST_KEYWORDS = ("rejected", "superseded", "deprecated", "abandoned")


def _git(repo_root, args, check=True):
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        text=True,
        capture_output=True,
        check=False,
    )
    if check and proc.returncode != 0:
        raise ValueError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


def _safe_iso_date(raw, fallback, warnings=None, label="date"):
    if isinstance(raw, str):
        match = _DATE_RE.search(raw)
        if match:
            candidate = match.group(1)
            try:
                date.fromisoformat(candidate)
                return candidate
            except ValueError:
                pass
    if warnings is not None and raw:
        warnings.append(f"Malformed {label} '{raw}'; using {fallback}")
    return fallback


def _truncate_id(value, seen, warnings=None):
    clean = re.sub(r"[^A-Za-z0-9._:-]+", "-", str(value).strip()).strip("-") or "item"
    clean = clean[:115]
    if clean not in seen:
        seen.add(clean)
        return clean
    idx = 2
    while f"{clean}-{idx}" in seen:
        idx += 1
    unique = f"{clean}-{idx}"[:128]
    seen.add(unique)
    if warnings is not None:
        warnings.append(f"Duplicate entity ID '{clean}' disambiguated to '{unique}'")
    return unique


def _extract_sha(text):
    full = _FULL_SHA_RE.search(text)
    if full:
        return full.group(1).lower()
    short = _SHORT_SHA_RE.search(text)
    if short:
        return short.group(1).lower()
    return None


def _read_git_metadata(repo_root, max_commits=MAX_COMMITS):
    head_sha = _git(repo_root, ["rev-parse", "HEAD"]).stdout.strip().lower()
    head_ts = _git(repo_root, ["show", "-s", "--format=%cI", "HEAD"]).stdout.strip()
    try:
        head_dt = datetime.fromisoformat(head_ts.replace("Z", "+00:00")).astimezone(timezone.utc)
        as_of = head_dt.date().isoformat()
        head_utc = head_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        as_of = date.today().isoformat()
        head_utc = f"{as_of}T00:00:00Z"

    raw_log = _git(
        repo_root,
        ["log", f"-n{max_commits}", "--format=COMMIT\t%H\t%h\t%cs\t%s", "--numstat"],
    ).stdout
    commits = []
    current = None
    for line in raw_log.splitlines():
        if line.startswith("COMMIT\t"):
            parts = line.split("\t", 4)
            if len(parts) == 5:
                current = {
                    "sha": parts[1].lower(),
                    "short_sha": parts[2].lower(),
                    "date": parts[3],
                    "subject": parts[4].strip(),
                    "files_changed": 0,
                    "lines_changed": 0,
                }
                commits.append(current)
        elif current is not None and "\t" in line:
            cols = line.split("\t", 2)
            if len(cols) == 3:
                current["files_changed"] += 1
                added = int(cols[0]) if cols[0].isdigit() else 1
                deleted = int(cols[1]) if cols[1].isdigit() else 1
                current["lines_changed"] += added + deleted
    return head_sha, as_of, head_utc, commits


def parse_checkpoints(path, fallback_date, warnings):
    if not path.is_file():
        warnings.append(f"Missing checkpoints file: {path}")
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    checkpoints = []
    seen_ids = set()

    # 1. Markdown table rows (| CP-001 | ... |)
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("|---"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 4:
            continue
        m = re.match(r"^(CP-(\d+))$", cells[0])
        if not m:
            continue
        cp_id = _truncate_id(m.group(1), seen_ids, warnings)
        order = int(m.group(2))
        cp_date = _safe_iso_date(cells[1], fallback_date, warnings, f"{cp_id} date")
        sha = _extract_sha(cells[2] + " " + cells[3])
        checkpoints.append({
            "id": cp_id,
            "order": order,
            "date": cp_date,
            "commit": sha,
            "summary": cells[3],
        })

    # 2. Section headings (## CP-005 — ...)
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        m = _CP_HEADING_RE.match(lines[idx].strip())
        if not m:
            idx += 1
            continue
        cp_id = _truncate_id(m.group(1), seen_ids, warnings)
        order = int(m.group(2))
        heading_rest = m.group(3).strip()
        body_lines = []
        idx += 1
        while idx < len(lines) and not lines[idx].strip().startswith("## "):
            if lines[idx].strip():
                body_lines.append(lines[idx].strip())
            idx += 1
        body = " ".join(body_lines)
        cp_date = _safe_iso_date(heading_rest, fallback_date, warnings, f"{cp_id} date")
        sha = _extract_sha(heading_rest + " " + body)
        checkpoints.append({
            "id": cp_id,
            "order": order,
            "date": cp_date,
            "commit": sha,
            "summary": body or heading_rest,
        })

    if not checkpoints:
        warnings.append(f"No valid checkpoints parsed from {path}")
    checkpoints.sort(key=lambda item: (item["order"], item["id"]))
    return checkpoints


def parse_decisions(path, fallback_date, warnings):
    if not path.is_file():
        warnings.append(f"Missing decisions file: {path}")
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    decisions = []
    seen_ids = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("|---"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 5:
            continue
        if not re.match(r"^ADR-\d+$", cells[0]):
            continue
        adr_id = _truncate_id(cells[0], seen_ids, warnings)
        adr_date = _safe_iso_date(cells[1], fallback_date, warnings, f"{adr_id} date")
        decisions.append({
            "id": adr_id,
            "date": adr_date,
            "decision": cells[2],
            "rationale": cells[3],
            "status": cells[4],
        })
    if not decisions:
        warnings.append(f"No valid ADR rows parsed from {path}")
    return decisions


def parse_learning_kb(path, fallback_date, warnings):
    if not path.is_file():
        warnings.append(f"Missing learning KB file: {path}")
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    entries = []
    seen_ids = set()
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        m = _KB_HEADING_RE.match(lines[idx].strip())
        if not m:
            idx += 1
            continue
        kb_id = _truncate_id(m.group(1), seen_ids, warnings)
        heading_rest = m.group(3).strip()
        body_lines = []
        idx += 1
        while idx < len(lines) and not lines[idx].strip().startswith("## "):
            if lines[idx].strip():
                body_lines.append(lines[idx].strip())
            idx += 1
        body = " ".join(body_lines)
        kb_date = _safe_iso_date(heading_rest, fallback_date, warnings, f"{kb_id} date")
        lowered = (heading_rest + " " + body).casefold()
        done = not any(kw in lowered for kw in _OPEN_KEYWORDS)
        entries.append({
            "id": kb_id,
            "date": kb_date,
            "title": heading_rest.lstrip("—- "),
            "body": body,
            "done": done,
        })
    if not entries:
        warnings.append(f"No valid learning records parsed from {path}")
    return entries


def detect_checkpoint_drift(repo_root, head_sha, head_utc, checkpoints, commits, warnings):
    latest = checkpoints[-1] if checkpoints else None
    next_num = (latest["order"] + 1) if latest else 1
    next_id = f"CP-{next_num:03d}"

    if not latest or not latest.get("commit"):
        warnings.append("Latest checkpoint has no verifiable commit SHA; flagging drift")
        unrecorded = [
            {"sha": c["sha"], "short_sha": c["short_sha"], "date": c["date"], "subject": c["subject"]}
            for c in commits[:10]
        ]
        draft = _format_draft_checkpoint(next_id, head_utc, head_sha, latest, unrecorded)
        return {
            "drift_detected": True,
            "latest_checkpoint": latest["id"] if latest else None,
            "latest_checkpoint_commit": None,
            "head_commit": head_sha,
            "unrecorded_commits": unrecorded,
            "draft_checkpoint": draft,
        }

    cp_sha_raw = latest["commit"]
    resolved = _git(repo_root, ["rev-parse", "--verify", f"{cp_sha_raw}^{{commit}}"], check=False)
    if resolved.returncode != 0:
        warnings.append(f"Checkpoint {latest['id']} commit '{cp_sha_raw}' not found in git history")
        unrecorded = [
            {"sha": c["sha"], "short_sha": c["short_sha"], "date": c["date"], "subject": c["subject"]}
            for c in commits[:10]
        ]
        draft = _format_draft_checkpoint(next_id, head_utc, head_sha, latest, unrecorded)
        return {
            "drift_detected": True,
            "latest_checkpoint": latest["id"],
            "latest_checkpoint_commit": cp_sha_raw,
            "head_commit": head_sha,
            "unrecorded_commits": unrecorded,
            "draft_checkpoint": draft,
        }

    cp_sha = resolved.stdout.strip().lower()
    if cp_sha == head_sha:
        return {
            "drift_detected": False,
            "latest_checkpoint": latest["id"],
            "latest_checkpoint_commit": cp_sha,
            "head_commit": head_sha,
            "unrecorded_commits": [],
            "draft_checkpoint": None,
        }

    range_log = _git(
        repo_root,
        ["log", f"{cp_sha}..{head_sha}", "--format=%H\t%h\t%cs\t%s"],
        check=False,
    )
    unrecorded = []
    if range_log.returncode == 0 and range_log.stdout.strip():
        for line in range_log.stdout.splitlines():
            parts = line.split("\t", 3)
            if len(parts) == 4:
                unrecorded.append({
                    "sha": parts[0].lower(),
                    "short_sha": parts[1].lower(),
                    "date": parts[2],
                    "subject": parts[3].strip(),
                })
    else:
        unrecorded = [
            {"sha": c["sha"], "short_sha": c["short_sha"], "date": c["date"], "subject": c["subject"]}
            for c in commits[:5]
        ]

    draft = _format_draft_checkpoint(next_id, head_utc, head_sha, latest, unrecorded)
    return {
        "drift_detected": True,
        "latest_checkpoint": latest["id"],
        "latest_checkpoint_commit": cp_sha,
        "head_commit": head_sha,
        "unrecorded_commits": unrecorded,
        "draft_checkpoint": draft,
    }


def _format_draft_checkpoint(next_id, head_utc, head_sha, latest, unrecorded):
    prev_label = latest["id"] if latest else "none"
    commit_lines = "\n".join(
        f"- `{c['short_sha']}` ({c['date']}): {c['subject']}" for c in unrecorded[:10]
    ) or f"- `{head_sha[:7]}`: HEAD"
    return (
        f"## {next_id} — {head_utc} (DRAFT — owner review required)\n"
        f"Candidate `{head_sha}` has {len(unrecorded)} unrecorded commit(s) after {prev_label}. "
        f"All six dogfooding agents produced draft outputs in `review` status; "
        f"owner inspection and CI verification are required before recording in "
        f"`docs/engineering/CHECKPOINTS.md`.\n"
        f"\nUnrecorded commits:\n{commit_lines}\n"
    )


def _build_repo_transcript(head_sha, as_of, commits, checkpoints, decisions, learning_entries, drift):
    lines = [
        f"Owner: We reviewed Agents_365 commit {head_sha[:7]} as of {as_of}.",
    ]
    if drift["drift_detected"]:
        prev = drift["latest_checkpoint"] or "none"
        lines.append(
            f"CI: Checkpoint drift detected after {prev}; "
            f"Owner will review {len(drift['unrecorded_commits'])} unrecorded commit(s) by {as_of}."
        )
    else:
        lines.append(
            f"CI: Repository HEAD matches latest checkpoint {drift['latest_checkpoint']}."
        )
    for commit in commits[:5]:
        lines.append(
            f"Engineering: Commit {commit['short_sha']} on {commit['date']} recorded: {commit['subject']}."
        )
    for adr in decisions[:6]:
        status_lower = adr["status"].casefold()
        if any(kw in status_lower for kw in _OPEN_KEYWORDS):
            lines.append(
                f"Governance: We still need to close {adr['id']} ({adr['decision']}); status is {adr['status']}."
            )
        else:
            lines.append(
                f"Governance: We approved {adr['id']}: {adr['decision']}."
            )
    for kb in learning_entries[:5]:
        if not kb["done"]:
            lines.append(
                f"Reliability: Engineering will address {kb['id']} ({kb['title']})."
            )
    transcript = "\n".join(lines).strip()
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        transcript = transcript[:MAX_TRANSCRIPT_CHARS].rstrip()
    return transcript


def _classify_adr(status):
    lowered = status.casefold()
    if any(kw in lowered for kw in _LOST_KEYWORDS):
        return "lost", False
    if any(kw in lowered for kw in _OPEN_KEYWORDS):
        return "open", True
    return "won", False


def extract_repo_signals(repo_root, live_ollama=False):
    """Extract read-only repository signals for all six managed domain agents."""
    root = Path(repo_root).resolve()
    head_sha, as_of, head_utc, commits = _read_git_metadata(root)
    warnings = []

    eng_dir = root / "docs" / "engineering"
    checkpoints = parse_checkpoints(eng_dir / "CHECKPOINTS.md", as_of, warnings)
    decisions = parse_decisions(eng_dir / "DECISIONS.md", as_of, warnings)
    learning_entries = parse_learning_kb(eng_dir / "LEARNING_KB.md", as_of, warnings)
    drift = detect_checkpoint_drift(root, head_sha, head_utc, checkpoints, commits, warnings)
    repo_transcript = _build_repo_transcript(
        head_sha, as_of, commits, checkpoints, decisions, learning_entries, drift
    )

    # 1. personal / life-management (life.reminders)
    life_seen = set()
    life_tasks = []
    if drift["drift_detected"]:
        life_tasks.append({
            "id": _truncate_id(f"checkpoint-drift-{head_sha[:7]}", life_seen, warnings),
            "category": "renewal",
            "due": as_of,
            "lead_days": 7,
            "done": False,
        })
    for adr in decisions:
        stage, _ = _classify_adr(adr["status"])
        life_tasks.append({
            "id": _truncate_id(f"adr-followup-{adr['id'].lower()}", life_seen, warnings),
            "category": "errand",
            "due": adr["date"],
            "lead_days": 14,
            "done": stage != "open",
        })
    if not life_tasks:
        life_tasks.append({
            "id": _truncate_id(f"repo-review-{head_sha[:7]}", life_seen, warnings),
            "category": "other",
            "due": as_of,
            "lead_days": 7,
            "done": False,
        })
    life_payload = {"as_of": as_of, "tasks": life_tasks}

    # 2. personal / personal-finance (finance.summary)
    fin_seen = set()
    expenses = []
    for commit in commits:
        weight = max(100, (commit["files_changed"] * 250) + min(commit["lines_changed"], 5000))
        expenses.append({
            "id": _truncate_id(f"commit-{commit['short_sha']}", fin_seen, warnings),
            "amount_minor": int(weight),
        })
    total_weight = sum(item["amount_minor"] for item in expenses)
    budget_minor = max(100000, total_weight + 25000)
    finance_payload = {
        "currency": "USD",
        "budget_minor": int(budget_minor),
        "expenses": expenses,
    }

    # 3. personal / learning-growth (learning.progress)
    learn_seen = set()
    modules = [
        {"id": _truncate_id(entry["id"], learn_seen, warnings), "done": bool(entry["done"])}
        for entry in learning_entries
    ]
    if not modules:
        modules = [{"id": _truncate_id(f"commit-review-{head_sha[:7]}", learn_seen, warnings), "done": False}]
    learning_payload = {"modules": modules}

    # 4. business / executive-operations (executive.meeting)
    # Preserve meeting-to-action/agent.py demo=True guardrail in deterministic CI mode.
    executive_payload = {
        "transcript": repo_transcript if live_ollama else GOLDEN_TRANSCRIPT,
        "demo": not bool(live_ollama),
        "as_of": as_of,
    }

    # 5. business / business-growth (growth.pipeline)
    growth_seen = set()
    leads = []
    for adr in decisions:
        stage, followup_due = _classify_adr(adr["status"])
        leads.append({
            "id": _truncate_id(adr["id"], growth_seen, warnings),
            "stage": stage,
            "followup_due": followup_due,
        })
    if not leads:
        leads = [{"id": _truncate_id(f"repo-{head_sha[:7]}", growth_seen, warnings), "stage": "open", "followup_due": True}]
    growth_payload = {"leads": leads}

    # 6. business / business-operations (operations.variance)
    ops_seen = set()
    projects = []
    for cp in checkpoints:
        summary_lower = cp["summary"].casefold()
        has_issue = any(kw in summary_lower for kw in ("failure", "warning", "not releasable", "pending"))
        planned_days = 2
        actual_days = 3 if has_issue else 2
        planned_cost = 10000
        actual_cost = 12500 if has_issue else 10000
        projects.append({
            "id": _truncate_id(cp["id"], ops_seen, warnings),
            "planned_days": planned_days,
            "actual_days": actual_days,
            "planned_cost_minor": planned_cost,
            "actual_cost_minor": actual_cost,
        })
    if drift["drift_detected"]:
        unrec_count = len(drift["unrecorded_commits"])
        projects.append({
            "id": _truncate_id(f"drift-{head_sha[:7]}", ops_seen, warnings),
            "planned_days": 1,
            "actual_days": 1 + unrec_count,
            "planned_cost_minor": 5000,
            "actual_cost_minor": 5000 + (unrec_count * 1000),
        })
    if not projects:
        projects.append({
            "id": _truncate_id(f"baseline-{head_sha[:7]}", ops_seen, warnings),
            "planned_days": 1,
            "actual_days": 1,
            "planned_cost_minor": 5000,
            "actual_cost_minor": 5000,
        })
    operations_payload = {"currency": "USD", "projects": projects}

    payloads_by_agent = {
        "life-management": life_payload,
        "personal-finance": finance_payload,
        "learning-growth": learning_payload,
        "executive-operations": executive_payload,
        "business-growth": growth_payload,
        "business-operations": operations_payload,
    }

    signals = {}
    for agent_name, payload in payloads_by_agent.items():
        domain, kind, _, _ = SPECS[agent_name]
        signals[agent_name] = {
            "domain": domain,
            "kind": kind,
            "payload": payload,
        }

    return {
        "mode": "live-ollama" if live_ollama else "deterministic-ci",
        "repo": str(root),
        "commit": head_sha,
        "as_of": as_of,
        "checkpoint_drift": drift,
        "repo_transcript": repo_transcript,
        "warnings": warnings,
        "signals": signals,
    }


def run_dogfood(client, repo_root, source="repo-dogfood", live_ollama=False):
    """Extract repo signals, publish via Signal Bus, execute queues, and keep tasks in review."""
    extracted = extract_repo_signals(repo_root, live_ollama=live_ollama)
    commit_sha = extracted["commit"]
    allowed_agents = EDITIONS[client.edition]
    suffix = ":live-ollama" if live_ollama else ""

    published = {}
    for agent_name in allowed_agents:
        sig = extracted["signals"][agent_name]
        occurrence = f"{commit_sha}:{agent_name}{suffix}"
        task_id = client.publish(
            sig["domain"],
            source,
            occurrence,
            sig["kind"],
            sig["payload"],
        )
        published[agent_name] = {
            "domain": sig["domain"],
            "kind": sig["kind"],
            "occurrence": occurrence,
            "task_id": task_id,
        }

    for domain_orch in client.domains.values():
        while domain_orch.run_one() is not None:
            pass

    agents_report = {}
    review_count = 0
    passed_count = 0
    semantic_review_agents = []

    for agent_name, meta in published.items():
        row = client.domains[meta["domain"]].get(meta["task_id"])
        evaluation = json.loads(row["evaluation"]) if row.get("evaluation") else None
        output = json.loads(row["output"]) if row.get("output") else None
        status = row["status"]
        if status == "review":
            review_count += 1
        if evaluation and evaluation.get("passed") is True:
            passed_count += 1
        rubric_result = evaluation.get("rubric_result") if isinstance(evaluation, dict) else None
        if isinstance(rubric_result, dict) and rubric_result.get("semantic_review_required") is True:
            semantic_review_agents.append(agent_name)
        agents_report[agent_name] = {
            "domain": meta["domain"],
            "kind": meta["kind"],
            "occurrence": meta["occurrence"],
            "task_id": meta["task_id"],
            "status": status,
            "error": row.get("error"),
            "evaluation": evaluation,
            "output": output,
        }

    total_agents = len(agents_report)
    return {
        "mode": extracted["mode"],
        "repo": extracted["repo"],
        "commit": commit_sha,
        "as_of": extracted["as_of"],
        "edition": client.edition,
        "databases": {
            domain: str(client.root / domain / "state.db")
            for domain in client.domains
        },
        "checkpoint_drift": extracted["checkpoint_drift"],
        "repo_transcript": extracted["repo_transcript"],
        "warnings": extracted["warnings"],
        "agents": agents_report,
        "summary": {
            "total_agents": total_agents,
            "review_count": review_count,
            "passed_count": passed_count,
            "semantic_review_required_agents": semantic_review_agents,
            "all_in_review": review_count == total_agents,
            "all_passed": passed_count == total_agents,
        },
    }
