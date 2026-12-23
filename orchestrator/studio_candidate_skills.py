"""Scoped specialist skills inspect the Builder's frozen staged blobs, never run them."""
import ast
from collections import Counter
import csv
import io
import json
from pathlib import Path

from core import fingerprint
from studio_application_gate import verify_contract
from studio_builder_handoff import bounded_git
from studio_packet_verify import object_pairs, reject_constant
from studio_diff_review import authorization_evidence, authorization_path, review_routes
from studio_delivery_skills import CHECKS as DELIVERY_CHECKS, SKILLS as DELIVERY_SKILLS, applies
from studio_review_skills import SKILLS as REVIEW_SKILLS, docs, review
from studio_verification_runner import snapshot_entries
from studio_skill_registry import active_skill
from studio_work_order import check

SKILLS = {"ux": "ux.streamlit-control-labels@1", "data": "data.structured-artifact-validation@1", **DELIVERY_SKILLS, **REVIEW_SKILLS}
WIDGETS = {"button", "checkbox", "color_picker", "date_input", "download_button", "file_uploader",
           "form_submit_button", "link_button", "multiselect", "number_input", "radio", "selectbox",
           "select_slider", "slider", "text_area", "text_input", "time_input", "toggle"}
MAX_BYTES = 512 * 1024
APPLICATION = "docs/engineering/agents365-application-contract.json"
DATA_SUFFIXES = {".json", ".jsonl", ".csv"}


def ui_controls(raw):
    if b"streamlit" not in raw:
        return []
    tree = ast.parse(raw)
    modules, direct = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "streamlit")
        if isinstance(node, ast.ImportFrom) and node.module == "streamlit":
            direct.update(a.asname or a.name for a in node.names if a.name in WIDGETS)
    controls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in direct:
            widget = f.id
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in modules and f.attr in WIDGETS:
            widget = f.attr
        else:
            continue
        label = next((kw.value for kw in node.keywords if kw.arg == "label"), node.args[0] if node.args else None)
        missing = ((label is None and not any(k.arg is None for k in node.keywords))
                   or (isinstance(label, ast.Constant)
                       and (not isinstance(label.value, str) or not label.value.strip())))
        controls.append((widget, node.lineno, missing))
    return sorted(controls, key=lambda item: item[1])


def ux_result(path, before, after):
    previous = Counter(widget for widget, _, missing in ui_controls(before) if missing)
    current = ui_controls(after)
    if not current:
        return None
    findings = []
    for widget, line, missing in current:
        if missing and previous[widget]:
            previous[widget] -= 1
        elif missing:
            findings.append({"code": "new_control_missing_label", "path": path, "line": line})
    return {"path": path, "controls_examined": len(current), "findings": findings}


def data_result(path, raw):
    suffix = Path(path).suffix.lower()
    if suffix not in DATA_SUFFIXES:
        return None
    report = {"path": path, "format": suffix[1:], "findings": []}
    try:
        text = raw.decode("utf-8")
        if suffix == ".csv":
            rows = csv.reader(io.StringIO(text, newline=""), strict=True)
            headings = next(rows, ())
            normalized = [heading.strip() for heading in headings]
            if not headings or not all(normalized) or len(normalized) != len(set(normalized)):
                raise ValueError("invalid CSV headings")
            for line, row in enumerate(rows, 2):
                if len(row) != len(headings):
                    report["findings"].append({"code": "csv_row_width_mismatch", "path": path, "line": line})
                    break
        else:
            def parse(value):
                return json.loads(value, object_pairs_hook=object_pairs, parse_constant=reject_constant)
            if suffix == ".jsonl":
                for line in text.splitlines():
                    parse(line)
            else:
                record = parse(text)
                if path == APPLICATION:
                    # This checks the schema/routing policy. It does not approve this content digest.
                    verify_contract(record, fingerprint(record))
    except (ValueError, csv.Error, RecursionError):
        report["findings"].append({"code": "invalid_structured_artifact", "path": path})
    return report


def candidate_quality(record, packet, *, langgraph):
    repo, order, pin = Path(record["candidate_path"]), record["work_order"], record["work_order_sha256"]
    scope = check(repo, packet, order, pin)
    if scope["candidate_sha256"] != record["receipt"]["candidate_sha256"]:
        raise ValueError("Candidate changed before staged-patch skills.")
    read = {}
    size = 0

    def blob(oid):
        nonlocal size
        if oid == "0" * 40:
            return b""
        if oid not in read:
            bound = int(bounded_git(repo, "cat-file", "-s", oid))
            size += bound
            if size > MAX_BYTES:
                raise ValueError("Candidate quality inspection exceeds its source limit.")
            raw = bounded_git(repo, "cat-file", "blob", oid)
            if len(raw) != bound:
                raise ValueError("Scoped data or UI source could not be inspected.")
            read[oid] = raw
        return read[oid]

    results = []
    routing = review_routes(scope["observed"])
    manifest = None

    def exists(path):
        nonlocal manifest
        if manifest is None:
            files = {path for path, _ in snapshot_entries(repo, scope)}
            folders = {str(parent) for path in files for parent in Path(path).parents}
            manifest = files | folders
        return path in manifest

    def run(role):
        files = []
        for row in scope["observed"]:
            path = row["path"]
            if role == "data":
                if Path(path).suffix.lower() not in DATA_SUFFIXES:
                    continue
                outcome = data_result(path, blob(row["after_blob"]))
            elif role in DELIVERY_CHECKS:
                if not applies(role, path):
                    continue
                before, after = blob(row["before_blob"]), blob(row["after_blob"])
                outcome = DELIVERY_CHECKS[role](path, before, after)
                if role == "security" and authorization_path(path):
                    evidence = authorization_evidence(path, before, after)
                    outcome["diff_review"] = evidence
                    outcome["findings"].extend(evidence["findings"])
            elif role == "code_review" and path.endswith(".py"):
                outcome = review(path, blob(row["before_blob"]), blob(row["after_blob"]))
            elif role == "docs" and path.lower().endswith(".md"):
                outcome = docs(path, blob(row["before_blob"]), blob(row["after_blob"]), exists)
            elif role == "ux" and path.endswith(".py"):
                try:
                    outcome = ux_result(path, blob(row["before_blob"]), blob(row["after_blob"]))
                except (SyntaxError, UnicodeError):
                    outcome = {"path": path, "findings": [{"code": "ui_source_unparseable", "path": path}]}
            else:
                continue
            if outcome is not None:
                files.append({"blob_oid": row["after_blob"], **outcome})
        status = "not_applicable" if not files else "failed" if any(x["findings"] for x in files) else "passed"
        results.append({"role": role, "skill": active_skill(SKILLS[role]), "status": status, "files": files})
        return True

    if langgraph is True:
        from studio_langgraph import run_roles
        if run_roles(tuple(SKILLS), run) is not None:
            raise ValueError("Candidate quality skills did not finish.")
    elif langgraph is False:
        for role in SKILLS:
            run(role)
    else:
        raise ValueError("Candidate quality routing mode is missing.")
    if len(results) != len(SKILLS) or check(repo, packet, order, pin) != scope:
        raise ValueError("Candidate changed during staged-patch skills.")
    coverage = {(report["role"], file["path"], file["blob_oid"])
                for report in results for file in report["files"]}
    missing = [{"path": file["path"], "role": role} for file in routing["files"]
               for role in file["required_roles"] if (role, file["path"], file["after_blob"]) not in coverage]
    return {"version": "studio-candidate-quality-v4", "candidate_sha256": scope["candidate_sha256"],
            "builder_receipt_sha256": record["receipt_sha256"], "checks": results,
            "diff_review": {**routing, "route_sha256": fingerprint(routing), "missing": missing},
            "blocks_qa": bool(missing) or any(r["status"] == "failed" for r in results),
            "release_authorized": False}
