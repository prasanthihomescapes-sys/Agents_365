"""Clean, fail-closed release validation; run from any directory."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(args, cwd=ROOT, env=None, capture=False):
    print("+", " ".join(map(str, args)), flush=True)
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    ).stdout


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def preflight():
    paths = run(["git", "ls-files", "-z"], capture=True).split("\0")
    patterns = [
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        r"\bgh[pousr]_[A-Za-z0-9]{30,}\b",
        r"\bgithub_pat_[A-Za-z0-9_]{40,}\b",
        r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b",
        r"\bAKIA[A-Z0-9]{16}\b",
    ]
    for rel in paths:
        if not rel:
            continue
        path = ROOT / rel
        if path.is_file() and path.stat().st_size < 2_000_000:
            content = path.read_text(encoding="utf-8", errors="ignore")
            require(
                not any(re.search(pattern, content) for pattern in patterns),
                "Potential credential in tracked file: " + rel,
            )
        if path.suffix == ".py":
            compile(path.read_bytes(), str(path), "exec")
        # These artifact classes must never be versioned.
        require(
            path.suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx"}
            and path.name != ".env",
            "Forbidden tracked artifact: " + rel,
        )
    run([PY, "-m", "pip", "check"])


def build_worker_image():
    docker = shutil.which("docker")
    require(docker is not None, "Docker engine is required for OCI worker isolation release validation")
    run([docker, "build", "-f", "orchestrator/Dockerfile", "--target", "worker", "-t", "agents365-worker:0.5", "."])


def tests(directory):
    run(
        [
            PY,
            "-c",
            "import unittest,sys; suite=unittest.defaultTestLoader.discover('tests'); "
            "r=unittest.TextTestRunner(verbosity=2).run(suite); "
            "sys.exit(0 if r.wasSuccessful() and not r.skipped and r.testsRun>0 else 1)",
        ],
        ROOT / directory,
    )


def smoke():
    # Entirely synthetic, unique temporary client with separate per-domain keys and encrypted DBs.
    sys.path.insert(0, str(ROOT / "orchestrator"))
    from auth import (
        OWNER_SCOPES,
        SCOPE_PUBLISH,
        generate_db_key,
        generate_domain_keypair,
        mint_token,
        write_protected_file,
    )
    from domain_contracts import SPECS

    with tempfile.TemporaryDirectory(prefix="agents365-release-") as temp:
        tmp = Path(temp)
        cwd = ROOT / "orchestrator"
        domain_cfg = {}
        for domain in ("personal", "business"):
            kid = f"ci-{domain}-key"
            priv, _, _, pub_pem = generate_domain_keypair(kid)
            pub_file = tmp / f"{domain}_pubkeys.json"
            pub_file.write_text(json.dumps({kid: pub_pem.decode("utf-8")}), encoding="utf-8")
            db_key_file = write_protected_file(tmp / f"{domain}_db.key", generate_db_key().hex())
            kinds = [k for d, k, _, _ in SPECS.values() if d == domain]
            conn_tok = mint_token(
                priv,
                key_id=kid,
                client="release-ci",
                domain=domain,
                role="connector",
                subject="fixture",
                scopes=(SCOPE_PUBLISH,),
                kinds=kinds,
            )
            owner_tok = mint_token(
                priv,
                key_id=kid,
                client="release-ci",
                domain=domain,
                role="owner",
                subject="ci",
                scopes=OWNER_SCOPES,
            )
            conn_file = write_protected_file(tmp / f"{domain}_conn.tok", conn_tok)
            owner_file = write_protected_file(tmp / f"{domain}_owner.tok", owner_tok)
            domain_cfg[domain] = (pub_file, db_key_file, conn_file, owner_file)

        def cli(domain, *args):
            pub_file, db_key_file, _, _ = domain_cfg[domain]
            base = [
                PY,
                "client_cli.py",
                "--root",
                temp,
                "--client",
                "release-ci",
                "--edition",
                "enterprise",
                "--domain",
                domain,
                "--public-keys",
                str(pub_file),
                "--db-key-file",
                str(db_key_file),
            ]
            return json.loads(run(base + list(args), cwd, capture=True))

        fixtures = [
            ("life-management", "personal"),
            ("personal-finance", "personal"),
            ("learning-growth", "personal"),
            ("executive-operations", "business"),
            ("business-growth", "business"),
            ("business-operations", "business"),
        ]
        for agent, domain in fixtures:
            _, _, conn_file, owner_file = domain_cfg[domain]
            submitted = cli(domain, "sample", agent, "--occurrence", "release-" + agent, "--token-file", str(conn_file))
            t = str(submitted["task"])
            require(submitted["domain"] == domain, "wrong domain")
            require(
                cli(domain, "sample", agent, "--occurrence", "release-" + agent, "--token-file", str(conn_file))
                == submitted,
                "duplicate signal",
            )
            require(str(cli(domain, "run")) == t, "wrong task claimed")
            row = cli(domain, "show", t)
            require(row["status"] == "review", f"{agent}: expected review, got {row['status']}")
            require(json.loads(row["evaluation"])["passed"] is True, agent + ": evaluation failed")
            cli(domain, "review", t, "--accept", "--token-file", str(owner_file))
            require(cli(domain, "show", t)["status"] == "succeeded", agent + ": acceptance failed")

        # Verify cross-domain token is rejected by CLI (fail closed).
        pub_b, db_key_b, _, _ = domain_cfg["business"]
        _, _, conn_p, _ = domain_cfg["personal"]
        bad = subprocess.run(
            [
                PY,
                "client_cli.py",
                "--root",
                temp,
                "--client",
                "release-ci",
                "--edition",
                "enterprise",
                "--domain",
                "business",
                "--public-keys",
                str(pub_b),
                "--db-key-file",
                str(db_key_b),
                "sample",
                "business-growth",
                "--occurrence",
                "cross-domain-attack",
                "--token-file",
                str(conn_p),
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
        )
        require(bad.returncode != 0, "Cross-domain token was unexpectedly accepted by CLI")

        # Verify both domain DBs are encrypted at rest (no plaintext SQLite header).
        for domain in ("personal", "business"):
            raw = (tmp / domain / "state.db").read_bytes()
            require(not raw.startswith(b"SQLite format 3"), f"{domain}/state.db is not encrypted at rest")

        _, _, conn_p, owner_p = domain_cfg["personal"]
        cli(
            "personal",
            "adapter-control",
            "personal-finance@1",
            "--no-enabled",
            "--reason",
            "fixture kill",
            "--token-file",
            str(owner_p),
        )
        t = str(cli("personal", "sample", "personal-finance", "--occurrence", "blocked", "--token-file", str(conn_p))["task"])
        cli("personal", "run")
        require(cli("personal", "show", t)["status"] == "blocked", "kill switch failed")
        t = str(cli("personal", "sample", "life-management", "--occurrence", "survivor", "--token-file", str(conn_p))["task"])
        cli("personal", "run")
        require(cli("personal", "show", t)["status"] == "review", "unrelated adapter failed")


def dashboard():
    from streamlit.testing.v1 import AppTest

    a = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=90).run()
    require(not a.exception, "Dashboard initial rendering failed")
    a.button[0].click().run()
    require(not a.exception, "Dashboard interaction failed")
    values = {m.label: m.value for m in a.metric}
    require(str(values.get("Evaluated drafts")) == "6", f"Dashboard expected six drafts: {values}")
    require(str(values.get("Other outcomes")) == "0", "Unexpected dashboard failure")
    print("Public dashboard smoke passed", flush=True)


def main():
    stages = [
        ("preflight", preflight),
        ("build_worker_image", build_worker_image),
        ("meeting_tests", lambda: tests("meeting-to-action")),
        ("orchestrator_tests", lambda: tests("orchestrator")),
        ("cli_smoke", smoke),
        ("dashboard_smoke", dashboard),
    ]
    evidence = {
        "commit": run(["git", "rev-parse", "HEAD"], capture=True).strip(),
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "stages": {},
    }
    dest = os.environ.get("RELEASE_EVIDENCE")
    try:
        for name, fn in stages:
            try:
                fn()
            except BaseException:
                evidence["stages"][name] = "failed"
                raise
            else:
                evidence["stages"][name] = "passed"
    finally:
        evidence["finished_utc"] = datetime.now(timezone.utc).isoformat()
        if dest:
            Path(dest).write_text(json.dumps(evidence, indent=2) + "\n")
        print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
