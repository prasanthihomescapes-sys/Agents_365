"""Bounded, read-only delivery policy checks for exact staged artifacts."""
from collections import Counter
from pathlib import PurePosixPath
import re

SKILLS = {
    "infrastructure": "infrastructure.container-base-pins@1",
    "network": "network.container-exposure-delta@1",
    "security": "security.redacted-credential-scan@1",
    "build_systems": "ci.syntax-and-dependency-lock@1",
}
IMAGE = re.compile(r"[^\s@]+@sha256:[0-9a-f]{64}\Z")
CREDENTIAL = re.compile(
    rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b|"
    rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b"
)
PIP_PIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*==[^\s;]+(?:\s|$)")
PIP_HASH = re.compile(r"(?:^|\s)--hash=sha256:[0-9a-f]{64}(?:\s|$)")


def container_file(path):
    name = PurePosixPath(path).name.lower()
    return (name.startswith(("dockerfile", "containerfile")) or name.endswith((".dockerfile", ".containerfile")))


def logical_lines(raw):
    """Small subset used for literal CI/Docker directives, no interpolation."""
    start, pending = 0, ""
    for number, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if not pending:
            start = number
        if line.endswith("\\"):
            pending += line[:-1].rstrip() + " "
        else:
            yield start, pending + line
            pending = ""
    if pending:
        raise ValueError("Unterminated directive.")


def findings(path, rows):
    return {"path": path, "findings": [
        {"path": path, "line": number, "code": code} if number else {"path": path, "code": code}
        for number, code in rows
    ]}


def unsafe_images(raw):
    stages = set()
    for number, line in logical_lines(raw):
        directive, *rest = line.split(maxsplit=1)
        body = rest[0] if rest else ""
        if directive.upper() != "FROM":
            continue
        parts = [t for t in body.split() if not t.startswith("--")]
        image = parts[0] if parts else ""
        if image.lower() != "scratch" and image.lower() not in stages and not IMAGE.fullmatch(image):
            yield number, image
        if len(parts) == 3 and parts[1].lower() == "as":
            stages.add(parts[2].lower())


def introduced(before, after):
    old = Counter(value for _, value in before)
    for number, value in after:
        if old[value]:
            old[value] -= 1
        else:
            yield number, value


def infrastructure(path, before, after):
    try:
        return findings(path, [(line, "new_unpinned_container_base")
                               for line, _ in introduced(unsafe_images(before), unsafe_images(after))])
    except (UnicodeError, ValueError):
        return findings(path, [(None, "container_spec_unreadable")])


def exposure(raw):
    for number, line in logical_lines(raw):
        directive, *rest = line.split(maxsplit=1)
        body = rest[0] if rest else ""
        if directive.upper() == "EXPOSE":
            for token in body.split():
                yield number, ("port", token.lower())
        elif directive.upper() == "RUN" and re.search(r"(?:^|\s)--network=host(?:\s|$)", body):
            yield number, ("host_network", "new")


def network(path, before, after):
    try:
        return findings(path, [(line, "new_container_exposure_or_host_network")
                               for line, _ in introduced(exposure(before), exposure(after))])
    except (UnicodeError, ValueError):
        return findings(path, [(None, "container_network_spec_unreadable")])


def candidates(raw):
    for number, line in enumerate(raw.splitlines(), 1):
        for m in CREDENTIAL.finditer(line):
            yield number, m.group()


def security(path, before, after):
    return findings(path, [(number, "new_credential_like_material_redacted")
                           for number, _ in introduced(candidates(before), candidates(after))])


def ci(path, before, after):
    del before
    try:
        if path.endswith(".py"):
            compile(after, "scoped-python", "exec", dont_inherit=True)
            return findings(path, [])
        entries = list(logical_lines(after))
        if not entries:
            return findings(path, [(None, "empty_dependency_lock")])
        return findings(path, [(number, "dependency_requires_pin_and_sha256")
                               for number, line in entries if not PIP_PIN.match(line) or not PIP_HASH.search(line)])
    except (SyntaxError, UnicodeError, ValueError):
        return findings(path, [(None, "python_or_lock_syntax_invalid")])


def applies(role, path):
    if role in ("infrastructure", "network"):
        return container_file(path)
    if role == "security":
        return True
    name = PurePosixPath(path).name.lower()
    return path.endswith(".py") or (name.startswith("requirements") and name.endswith(".lock"))


CHECKS = {"infrastructure": infrastructure, "network": network, "security": security, "build_systems": ci}
