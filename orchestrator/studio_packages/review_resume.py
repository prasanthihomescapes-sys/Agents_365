"""Reopen a pinned Studio review bundle without extracting or trusting its receipt."""
from hashlib import sha256
from io import BytesIO
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as CompressionError

from .archive import contract_for, doc
from .recipes.release_review import RECIPE, render_report, review
from .review_session import run_review
from .service import PackageBrief

MAX_BUNDLE = 512 * 1024
MEMBERS = {"contract.json": 4096, "input.json": 64 * 1024,
           "release-review.json": 256 * 1024, "build_receipt.json": 64 * 1024}


def read_bundle(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BUNDLE:
        raise ValueError("Review bundle must be a ZIP below 512 KiB.")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) != len(MEMBERS) or {f.filename for f in entries} != set(MEMBERS):
                raise ValueError("Only the four original Studio evidence files are allowed.")
            result = {}
            for item in entries:
                limit = MEMBERS[item.filename]
                if (not 0 < item.file_size <= limit or item.flag_bits & 1
                        or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                    raise ValueError("Unsupported ZIP entry.")
                if item.filename != "build_receipt.json":
                    with archive.open(item) as source:
                        body = source.read(limit + 1)
                    if len(body) != item.file_size or len(body) > limit:
                        raise ValueError("ZIP entry exceeds its limit.")
                    result[item.filename] = body
            return result
    except (BadZipFile, CompressionError, EOFError, NotImplementedError, RuntimeError) as error:
        raise ValueError("Invalid evidence ZIP.") from error


def resume_review(repository, raw, expected_digest):
    if not isinstance(expected_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_digest):
        raise ValueError("An independently retained report SHA-256 is required.")
    files = read_bundle(raw)
    report = files["release-review.json"]
    if sha256(report).hexdigest() != expected_digest:
        raise ValueError("The report does not match the supplied digest.")
    brief = PackageBrief.checked("Release Review", "Engineering", repository, RECIPE)
    contract = contract_for(brief, brief.recipe)
    if files["contract.json"] != doc(contract):
        raise ValueError("The bundle contract does not match the selected repository.")
    evidence = files["input.json"]
    if render_report(review(contract, evidence)) != report:
        raise ValueError("The report cannot be reproduced from the bundle evidence.")
    # Never import planning authority. Studio makes a fresh planning receipt.
    return run_review(repository, evidence)
