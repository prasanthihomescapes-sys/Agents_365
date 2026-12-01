"""Create private, non-overwriting demo access-code files outside the checkout."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "orchestrator"))
from tester_auth import ENV, accounts, code_hash


def create_pack(destination, usernames):
    destination = Path(destination).resolve()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError("Use a private directory outside the repository")
    if len(set(usernames)) != len(usernames):
        raise ValueError("Duplicate username")
    codes = {name: secrets.token_urlsafe(32) for name in usernames}
    raw = json.dumps({name: code_hash(name, code) for name, code in codes.items()},
                     separators=(",", ":"))
    accounts(raw)
    destination.mkdir(parents=True, exist_ok=True)
    files = {
        "agents365-testers.env": (
            "# Import only after the reviewed tester-login code is deployed.\n"
            "AGENTS365_LIVE_ENABLED=0\nAGENTS365_QUOTA_CONFIRMED=0\n"
            "AGENTS365_PERSISTENT_LEDGER_CONFIRMED=0\n" + ENV + "=" + raw + "\n"),
        "agents365-tester-access.txt": (
            "PRIVATE - share each tester only their own username and access code.\n"
            "Demo-only; no Google, administrator or live-inference access.\n"
            "These accounts work only after the reviewed code and configuration are deployed.\n\n" +
            "\n\n".join("Username: " + name + "\nAccess code: " + code for name, code in codes.items()) +
            "\n\nKeep this file outside Git. Lost code: generate a new pack and replace the hashes.\n")}
    if any((destination / name).exists() for name in files):
        raise FileExistsError("Pack already exists; never overwrite credentials implicitly")
    for name, content in files.items():
        fd = os.open(destination / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    return list(files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("usernames", nargs="+")
    args = parser.parse_args()
    for filename in create_pack(args.output, args.usernames):
        print("Created private file: " + filename)
