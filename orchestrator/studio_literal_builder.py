"""Offline Builder tool: author one approved Python literal change from a frozen Git blob."""
import ast
import difflib
import hashlib
import re

from core import fingerprint
from studio_builder_handoff import bounded_git

VERSION = "studio-local-literal-edit-v1"
SKILL = "build.python-literal-edit@1"
MAX_SOURCE = 128 * 1024
FIELDS = {"path", "name", "previous", "replacement"}
NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


class LiteralBlocked(ValueError):
    """The read-only local authoring tool rejected a change before producing a patch."""


def need(condition, reason):
    if not condition:
        raise LiteralBlocked(reason)


def scalar(value):
    if type(value) is str:
        return 0 < len(value) <= 240 and all(ch.isprintable() for ch in value)
    return type(value) is bool or (type(value) is int and 0 <= value <= 1000000)


def edit_plan(edit, contract):
    """Project one exact tracked source reference; never use working files as authority."""
    need(type(edit) is dict and set(edit) == FIELDS, "Local edit fields are invalid.")
    path, name, old, new = (edit[key] for key in ("path", "name", "previous", "replacement"))
    need(type(path) is str and path.endswith(".py") and type(name) is str and NAME.fullmatch(name),
         "Local edit needs a Python file and a named constant.")
    need(scalar(old) and scalar(new) and type(old) is type(new) and old != new,
         "Local edit needs distinct literals of the same supported type.")
    context = contract["context"]
    refs = context["evidence"]["base_source_refs"]
    need(context["authority"]["allow_paths"] == [path] and len(refs) == 1
         and refs[0]["path"] == path and refs[0]["state"] == "tracked_at_base",
         "Local edit must match exactly one approved tracked Python file.")
    return {"version": VERSION, "edit": dict(edit), "blob_oid": refs[0]["blob_oid"],
            "context_sha256": fingerprint(context), "release_authorized": False}


def rewrite(raw, edit):
    need(raw.endswith(b"\n") and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf"),
         "Local edit requires plain UTF-8 source with LF line endings.")
    text = raw.decode("utf-8")
    tree = ast.parse(text)
    name = edit["name"]
    matches = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            matches.append((node, targets))
    need(len(matches) == 1, "Local edit constant is missing or ambiguous.")
    node, targets = matches[0]
    value = node.value
    need(len(targets) == 1 and not isinstance(node, ast.AugAssign)
         and isinstance(value, ast.Constant) and type(value.value) is type(edit["previous"])
         and value.value == edit["previous"] and value.lineno == value.end_lineno,
         "Local edit previous literal does not match the approved source.")
    # AST columns are UTF-8 byte offsets, including on lines with non-ASCII text.
    lines = raw.split(b"\n")
    line = lines[value.lineno - 1]
    lines[value.lineno - 1] = (line[:value.col_offset] + repr(edit["replacement"]).encode("utf-8")
                               + line[value.end_col_offset:])
    after = b"\n".join(lines).decode("utf-8")
    compile(after, "<local-builder-candidate>", "exec")  # syntax only; never invoke the candidate
    return text, after


class LiteralBuilder:
    """Trusted host tool with no subprocess other than fixed read-only Git operations."""

    def __init__(self, repo, contract, edit):
        self._repo = repo
        self._plan = edit_plan(edit, contract)
        self.adapter_id = "edit_" + fingerprint(self._plan)[:59]

    def propose(self, request):
        need(fingerprint(request["context"]) == self._plan["context_sha256"],
             "Local edit context changed.")
        oid = self._plan["blob_oid"]
        size = int(bounded_git(self._repo, "cat-file", "-s", oid))
        need(0 < size <= MAX_SOURCE, "Approved source exceeds the local edit limit.")
        raw = bounded_git(self._repo, "cat-file", "blob", oid)
        need(len(raw) == size and hashlib.sha1(f"blob {size}\0".encode() + raw).hexdigest() == oid,
             "Approved local source blob could not be verified.")
        edit = self._plan["edit"]
        try:
            before, after = rewrite(raw, edit)
        except (SyntaxError, UnicodeError, RecursionError):
            raise LiteralBlocked("Approved Python source could not be parsed.") from None
        path = edit["path"]
        change = "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                              fromfile=f"a/{path}", tofile=f"b/{path}"))
        need(change, "Local edit did not change the approved file.")
        return (f"diff --git a/{path} b/{path}\n" + change).encode("utf-8")
