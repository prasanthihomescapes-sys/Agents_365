"""Add review requirements from the verified staged paths, never from model claims."""
import ast
from collections import Counter
from pathlib import PurePosixPath
import re

from studio_delivery_skills import container_file

VERSION = "studio-diff-review-v1"
AUTH_PART = re.compile(r"(?:^|[_-])(?:auth|authn|authz|oauth|permission|permissions|rbac|acl)(?:$|[_-])")
AUTH_SKILL = "security.python-denial-guard-delta@1"
ARTIFACTS = {".csv", ".json", ".jsonl"}


def authorization_path(path):
    parts = PurePosixPath(path.lower())
    return parts.suffix == ".py" and any(AUTH_PART.search(p) for p in (*parts.parts[:-1], parts.stem))


def review_routes(observed):
    """Requirements are additive; baseline reviewers remain independent of this overlay."""
    selections = []
    for row in sorted(observed, key=lambda item: item["path"]):
        path = row["path"]
        route = PurePosixPath(path.lower())
        surfaces = {}
        if authorization_path(path):
            surfaces["authorization"] = ("security", "code_review", "build_systems")
        if container_file(path):
            surfaces["container"] = ("infrastructure", "network", "security")
        if route.name.startswith("requirements") and route.name.endswith(".lock"):
            surfaces["dependency_lock"] = ("build_systems", "security")
        if route.suffix in ARTIFACTS:
            surfaces["structured_data"] = ("data", "security")
        if surfaces:
            selections.append({"path": path, "before_blob": row["before_blob"], "after_blob": row["after_blob"],
                               "surfaces": list(surfaces),
                               "required_roles": sorted({role for roles in surfaces.values() for role in roles})})
    return {"version": VERSION, "files": selections, "release_authorized": False}


def denial_checks(raw):
    checks = Counter()

    def scan(node, scope=()):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = (*scope, node.name)
        if isinstance(node, ast.Assert):
            checks[(scope, "assert", ast.dump(node.test))] += 1
        if isinstance(node, ast.If):
            for branch, nodes in (("then", node.body), ("else", node.orelse)):
                for stmt in nodes:
                    if (isinstance(stmt, ast.Raise)
                            or isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Constant)
                            and (stmt.value.value is False or stmt.value.value is None)):
                        checks[(scope, branch, ast.dump(node.test))] += 1
                        break
        for child in ast.iter_child_nodes(node):
            scan(child, scope)

    scan(ast.parse(raw))
    return checks


def authorization_evidence(path, before, after):
    """Flag missing recognizable denial guards; never execute or certify auth code."""
    findings = []
    try:
        old, new = denial_checks(before), denial_checks(after)
        removed = sum((old - new).values())
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        removed = None
        findings.append({"path": path, "code": "authorization_source_unreadable"})
    if removed:
        findings.append({"path": path, "code": "authorization_denial_guard_changed_or_removed"})
    return {"skill": AUTH_SKILL, "removed_guard_count": removed, "findings": findings}
