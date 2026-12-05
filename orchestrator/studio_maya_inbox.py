"""Optional private local outbox for one approved Maya request per exact review."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import secrets
import stat

from core import fingerprint
from studio_builder_handoff import prepare_builder
from studio_maya_bridge import MAX_WIRE, make_request
from studio_packet_verify import object_pairs, reject_constant
from studio_work_order_ui import repository_order

SETTING = "AGENTS365_STUDIO_MAYA_OUTBOX"
VERSION = "studio-maya-outbox-v1"


@contextmanager
def private_directory(root, repo):
    path = Path(root)
    if not path.is_absolute() or not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("Configure an absolute private local outbox.")
    if path.resolve().is_relative_to(Path(repo).resolve()):
        raise ValueError("The outbox must stay outside the source checkout.")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("The outbox must be owned by the Studio user with mode 0700.")
        yield fd
    finally:
        os.close(fd)


def record_name(packet, scope):
    return fingerprint([packet, scope]) + ".json"


def exact_record(packet, handoff, scope, order):
    order = repository_order(packet, handoff, scope, prior=order)
    repo, paths = scope
    pin = order["work_order_sha256"]
    child = prepare_builder(Path(repo), packet, order["work_order"], pin, list(paths))
    request = make_request(Path(repo), packet, order, child, pin, child["contract_sha256"])
    return {"version": VERSION, "order": order, "request": request}


def save_outbox(root, packet, handoff, scope, order):
    """Call only on explicit local operator approval; never store a response or a secret."""
    record = exact_record(packet, handoff, scope, order)
    data = json.dumps(record, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_WIRE:
        raise ValueError("The request exceeds its size bound.")
    name = record_name(packet, scope)
    with private_directory(root, scope[0]) as directory:
        temporary = "." + secrets.token_hex(16)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
    return record


def load_outbox(root, packet, handoff, scope):
    """Never trust the saved bytes alone: rederive and check the exact live scope."""
    with private_directory(root, scope[0]) as directory:
        fd = os.open(record_name(packet, scope), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                raise ValueError("The saved request is not a private regular file.")
            data = source.read(MAX_WIRE + 1)
    if not 0 < len(data) <= MAX_WIRE:
        raise ValueError("Invalid saved request size.")
    record = json.loads(data.decode("utf-8"), object_pairs_hook=object_pairs,
                        parse_constant=reject_constant)
    if not isinstance(record, dict) or not isinstance(record.get("order"), dict):
        raise ValueError("Invalid saved request.")
    if record != exact_record(packet, handoff, scope, record["order"]):
        raise ValueError("Saved request does not match the current scope.")
    return record
