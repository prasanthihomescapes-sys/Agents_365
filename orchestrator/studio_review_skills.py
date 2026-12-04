"""Read-only candidate review skills; no imports of candidate source or calls to URLs."""
import ast
from collections import Counter
import posixpath
import re
from urllib.parse import unquote, urlsplit

SKILLS = {"code_review": "review.python-public-definitions@1", "docs": "docs.staged-local-links@1"}
LINK = re.compile(r"\[[^\]\n]+\]\(\s*(?:<([^>\n]+)>|([^\s)]+))")
REFERENCE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*(?:<([^>\n]+)>|(\S+))")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def public_definitions(raw):
    return {node.name for node in ast.parse(raw).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and not node.name.startswith("_")}


def review(path, before, after):
    try:
        previous, current = public_definitions(before), public_definitions(after)
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        return {"path": path, "findings": [{"code": "review_source_unparseable", "path": path}]}
    return {"path": path, "public_definitions_examined": len(previous | current),
            "findings": [{"code": "public_definition_removed", "path": path, "definition": name}
                         for name in sorted(previous - current)]}


def local_targets(raw):
    fence = None
    for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        if marker := FENCE.match(line):
            token, tail = marker.groups()
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not tail.strip():
                fence = None
            continue
        if fence or line.startswith(("    ", "\t")):
            continue
        ref = REFERENCE.match(line)
        for match in [*([ref] if ref else []), *LINK.finditer(line)]:
            link = match[1] or match[2]
            if link.startswith(("/", "#")):
                continue
            try:
                url = urlsplit(link)
            except ValueError:
                continue
            if url.path and not url.scheme and not url.netloc:
                yield number, unquote(url.path)


def docs(path, before, after, exists):
    try:
        previous = Counter(target for _, target in local_targets(before))
        current = list(local_targets(after))
    except UnicodeError:
        return {"path": path, "findings": [{"code": "docs_source_unreadable", "path": path}]}
    findings = []
    for line, target in current:
        if previous[target]:
            previous[target] -= 1
            continue
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        if resolved == ".." or resolved.startswith("../") or not exists(resolved):
            findings.append({"code": "new_local_doc_target_missing", "path": path, "line": line})
    return {"path": path, "local_links_examined": len(current), "findings": findings}
