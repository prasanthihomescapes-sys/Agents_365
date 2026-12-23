"""Replay a scoped Studio candidate in a local, explicitly approved Docker capsule."""
import argparse
import hashlib
import hmac
import json
import os
import re
import selectors
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from core import fingerprint
from studio_packet_verify import InvalidPacket, is_digest, load_packet
from studio_work_order import WorkOrderError, check, git, is_oid

POLICY = "studio-local-verification-v16"
MAX_SECONDS = 120
MAX_OUTPUT = 256 * 1024
MAX_FILE = 2 * 1024 * 1024
MAX_SNAPSHOT = 16 * 1024 * 1024
MAX_FILES = 1200
DOCKER_SOCKET = Path("/var/run/docker.sock")
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
SAFE_PART = re.compile(r"[A-Za-z0-9_.-]{1,100}")
IMAGE = re.compile(r"sha256:[0-9a-f]{64}")

STUDIO_TESTS = (
    "test_coding_pilot.py", "test_engineering_studio.py", "test_studio_packet_verify.py",
    "test_studio_work_order.py", "test_studio_verification_runner.py", "test_studio_shared_gates.py", "test_studio_review_handoff.py",
    "test_studio_builder_handoff.py", "test_studio_builder_context.py", "test_studio_memory.py",
    "test_studio_simulated_capability.py", "test_studio_eval_gate.py", "test_studio_skill_registry.py",
    "test_studio_application_gate.py",
    "test_studio_rollback_rehearsal.py", "test_studio_run_status.py",
)
MIN_STUDIO_TESTS = 154

PROFILES = {
    "boundary-smoke": (
        "import os,socket,tempfile; from pathlib import Path; "
        "flags=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line); "
        "assert os.getuid()==65534 and os.getgid()==65534, 'Unexpected uid/gid'; "
        "assert int(flags['CapEff'].strip(),16)==0 and flags['NoNewPrivs'].strip()=='1', 'Unexpected privileges'; "
        "assert {n for _,n in socket.if_nameindex()}=={'lo'}, 'Unexpected network interface'; "
        "assert os.statvfs('/').f_flag & os.ST_RDONLY, 'Root not read-only'; "
        "assert os.statvfs('/candidate').f_flag & os.ST_RDONLY, 'Candidate not read-only'; "
        "assert not Path('/candidate/.git').exists() and not Path('/var/run/docker.sock').exists(), 'Control plane mounted'; "
        "assert 'AGENTS365_SMOKE_SENTINEL' not in os.environ, 'Host canary leaked'; "
        "p=tempfile.TemporaryFile(dir='/tmp'); p.write(b'bounded scratch'); p.close(); "
        "print('Container boundary check passed')"
    ),
    "syntax": (
        "from pathlib import Path; "
        "files=list(Path('/candidate').rglob('*.py')); "
        "assert files, 'No Python sources to check'; "
        "[compile(p.read_bytes(),str(p),'exec') for p in files]; "
        "print(f'Compiled {len(files)} Python files')"
    ),
    "studio-dogfood": (
        "from runpy import run_path; "
        "summary=run_path('/candidate/orchestrator/studio_ci_evidence_summary.py')['summarize']; "
        "all_gates=('input','tool','output','policy'); "
        "assert summary(all_gates)=={'state':'ready_for_review','missing':[],'release_authorized':False}; "
        "assert summary(('input','tool','output'))=={'state':'blocked_missing_evidence',"
        "'missing':['policy'],'release_authorized':False}; "
        "assert summary(())=={'state':'blocked_missing_evidence','missing':list(all_gates),"
        "'release_authorized':False}; "
        "assert summary(('input','unverified'))=={'state':'blocked_invalid_evidence','missing':[],"
        "'release_authorized':False}; "
        "assert summary(('input','input'))=={'state':'blocked_invalid_evidence','missing':[],"
        "'release_authorized':False}; "
        "print('Dogfood review summary passed all five fixed cases')"
    ),
    "studio-unit": (
        "import sys,unittest; sys.path.insert(0,'/candidate/orchestrator'); "
        "suites=[unittest.TestLoader().discover('/candidate/orchestrator/tests',pattern=name) "
        f"for name in {STUDIO_TESTS!r}]; "
        "assert all(s.countTestCases() for s in suites), 'A required Studio module has no tests'; "
        "result=unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(suites)); "
        f"sys.exit(0 if result.testsRun >= {MIN_STUDIO_TESTS} "
        "and result.wasSuccessful() and not result.skipped else 1)"
    ),
}
FLAGS = (
    "--pull=never", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
    "--security-opt=no-new-privileges", "--user=65534:65534", "--no-healthcheck",
    "--memory=512m", "--cpus=1.0", "--pids-limit=96", "--log-driver=none",
    "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777",
)
BOOT = ("--entrypoint=/usr/bin/env", "--workdir=/candidate")
WORKER = (
    "-i", f"PATH={SYSTEM_PATH}", "HOME=/tmp", "TMPDIR=/tmp",
    "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1", "MKL_NUM_THREADS=1",
    "NUMEXPR_MAX_THREADS=1", "ARROW_NUM_THREADS=1",
    "/usr/local/bin/python", "-I", "-B", "-c",
)


class RunnerError(ValueError):
    """Fail-closed verification errors. Untrusted subprocess output is not disclosed."""


def require(value, message):
    if not value:
        raise RunnerError(message)


def bound_policy(profile):
    require(isinstance(profile, str) and profile in PROFILES, "Unknown verification profile.")
    return fingerprint([POLICY, profile, PROFILES[profile], FLAGS, BOOT, WORKER, MAX_SECONDS,
                        MAX_OUTPUT, MAX_FILE, MAX_SNAPSHOT, MAX_FILES])


def prepare(repo, packet, order, approved_order, image_id, profile):
    require(isinstance(image_id, str) and IMAGE.fullmatch(image_id), "Pin a full local Docker image ID.")
    policy_digest = bound_policy(profile)
    scope = check(repo, packet, order, approved_order)
    capsule = {
        "policy": POLICY, "policy_sha256": policy_digest, "profile": profile,
        "image_id": image_id, "work_order_sha256": scope["work_order_sha256"],
        "candidate_sha256": scope["candidate_sha256"], "expires_at": order["expires_at"],
    }
    return {"status": "capsule_draft", "capsule": capsule, "capsule_sha256": fingerprint(capsule),
            "tests_ran": False, "release_authorized": False}


def safe_path(path):
    parts = path.split("/")
    require(0 < len(path) <= 240 and all(
        SAFE_PART.fullmatch(part) and part.lower() not in (".", "..", ".git", ".env")
        and not part.lower().startswith(".env.") for part in parts
    ) and not path.lower().endswith((".pem", ".key", ".p12", ".pfx")), "Unsafe candidate snapshot path.")
    return parts


def snapshot_entries(repo, scope):
    """Derive the exact manifest from the checked base tree and staged blob identities."""
    entries = {}
    raw = git(repo, "ls-tree", "-r", "--full-tree", "-z", scope["base_tree"])
    for record in raw.removesuffix(b"\0").split(b"\0"):
        metadata, name = record.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        path = name.decode("ascii")
        safe_path(path)
        require(kind == "blob" and mode in ("100644", "100755") and is_oid(oid),
                "Candidate baseline contains a link, submodule, or non-regular object.")
        entries[path] = (mode, oid)
    for row in scope["observed"]:
        path = row["path"]
        safe_path(path)
        require((row["change"] == "A" and path not in entries)
                or (row["change"] == "M" and entries.get(path) == ("100644", row["before_blob"])),
                "Candidate no longer matches the approved baseline.")
        require(is_oid(row["after_blob"]), "Candidate blob identity is invalid.")
        entries[path] = ("100644", row["after_blob"])
    require(0 < len(entries) <= MAX_FILES, "Candidate file count exceeds the limit.")

    return sorted(entries.items())


def snapshot_digest(entries):
    return fingerprint([[path, *entry] for path, entry in entries])


def export(repo, target, scope):
    """Materialize proven blobs only. No checkout hooks, worktree files or .git mounts."""
    entries = snapshot_entries(repo, scope)
    target.mkdir(mode=0o755)
    total = 0
    for path, (mode, oid) in entries:
        size = int(git(repo, "cat-file", "-s", oid))
        total += size
        require(0 <= size <= MAX_FILE and total <= MAX_SNAPSHOT, "Candidate exceeds the snapshot byte limit.")
        content = git(repo, "cat-file", "blob", oid)
        header = f"blob {len(content)}\0".encode()
        require(size == len(content) and hashlib.sha1(header + content).hexdigest() == oid,
                "Candidate blob failed identity verification.")
        file = target.joinpath(*safe_path(path))
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        with file.open("xb") as output:
            output.write(content)
        file.chmod(0o644 if mode == "100644" else 0o755)
    # Ensure an unprivileged container can traverse the exported snapshot under any umask.
    for directory, _, _ in os.walk(target):
        Path(directory).chmod(0o755)
    return snapshot_digest(entries)


def docker_args(snapshot, image, name, profile):
    require(profile in PROFILES and IMAGE.fullmatch(image), "Invalid fixed-profile invocation.")
    return [
        "run", *FLAGS, "--name", name,
        "--mount", f"type=bind,src={snapshot},dst=/candidate,readonly",
        *BOOT, image, *WORKER, PROFILES[profile],
    ]


FAILED_CASE = re.compile(rb"^(FAIL|ERROR): (test_[A-Za-z0-9_]+) \(([A-Za-z0-9_.]+)\)", re.MULTILINE)


def failure_fingerprint(output):
    """Compare failing unittest cases without depending on timing or keeping log text."""
    cases = sorted(set(FAILED_CASE.findall(output)))
    return hashlib.sha256(repr(cases).encode("ascii")).hexdigest() if cases else None


class RunnerUnavailable(RunnerError):
    """The required runner was missing before any candidate execution."""


class DockerRunner:
    def __init__(self, private_home, *, failure_evidence=False):
        self.failure_evidence = failure_evidence
        binary = shutil.which("docker", path=SYSTEM_PATH)
        try:
            available = stat.S_ISSOCK(DOCKER_SOCKET.stat().st_mode)
        except OSError:
            available = False
        if not (binary and available):
            raise RunnerUnavailable("Isolated runner unavailable: local Docker socket and CLI are required.")
        self.prefix = [binary, "--host", f"unix://{DOCKER_SOCKET}"]
        self.env = {"PATH": SYSTEM_PATH, "HOME": str(private_home), "DOCKER_CONFIG": str(private_home),
                    "LC_ALL": "C"}

    def call(self, *args):
        try:
            r = subprocess.run([*self.prefix, *args], env=self.env, stdin=subprocess.DEVNULL,
                               capture_output=True, check=True, timeout=12)
        except (OSError, subprocess.SubprocessError):
            raise RunnerError("Local Docker metadata or cleanup could not be verified.") from None
        return r.stdout.decode("ascii").strip()

    def ensure_image(self, image):
        raw = self.call("image", "inspect", "--format", "{{.Id}}|{{.Os}}|{{json .Config.Volumes}}", image)
        require(raw in (f"{image}|linux|null", f"{image}|linux|{{}}"),
                "Preload the exact approved Linux image without declared volumes.")

    def cleanup(self, name):
        args = ("container", "ls", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}")
        found = self.call(*args)
        if found == name:
            self.call("container", "rm", "-f", name)
        else:
            require(not found, "Unexpected container found during cleanup.")
        require(not self.call(*args), "Verification container cleanup did not complete.")

    def run(self, snapshot, image, profile, timeout):
        name = "agents365-verify-" + uuid.uuid4().hex
        args = docker_args(snapshot, image, name, profile)
        deadline = time.monotonic() + timeout
        digest, size = hashlib.sha256(), 0
        observed = bytearray() if profile == "studio-unit" and self.failure_evidence else None
        try:
            with subprocess.Popen([*self.prefix, *args], env=self.env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
                try:
                    with selectors.DefaultSelector() as selector:
                        selector.register(proc.stdout, selectors.EVENT_READ)
                        while True:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0 or not selector.select(remaining):
                                raise RunnerError("Isolated verification exceeded its deadline.")
                            data = os.read(proc.stdout.fileno(), 8192)
                            if not data:
                                break
                            size += len(data)
                            require(size <= MAX_OUTPUT, "Verification output exceeded its limit.")
                            digest.update(data)
                            if observed is not None:
                                observed.extend(data)
                    status = proc.wait(timeout=max(0.01, deadline - time.monotonic()))
                except BaseException:
                    if proc.poll() is None:
                        proc.kill()
                    raise
        except (OSError, subprocess.TimeoutExpired):
            raise RunnerError("Isolated verification process did not complete.") from None
        finally:
            self.cleanup(name)
        require(status not in (125, 126, 127), "Isolated runner, image, or fixed entry point could not start.")
        result = {"exit_code": status, "output_sha256": digest.hexdigest(), "output_bytes": size}
        if status != 0 and observed is not None and (pin := failure_fingerprint(observed)) is not None:
            result["failure_sha256"] = pin
        return result


def run(repo, packet, order, capsule, approved_capsule, *, backend=None, failure_evidence=False):
    require(is_digest(approved_capsule) and isinstance(capsule, dict), "A trusted capsule digest is required.")
    require(hmac.compare_digest(approved_capsule, fingerprint(capsule)), "Approved capsule digest does not match.")
    require(set(capsule) == {"policy", "policy_sha256", "profile", "image_id", "work_order_sha256",
                             "candidate_sha256", "expires_at"}, "Invalid verification capsule.")
    fresh = prepare(repo, packet, order, capsule["work_order_sha256"], capsule["image_id"], capsule["profile"])
    require(fresh["capsule"] == capsule, "Candidate or verification policy changed after approval.")
    scope = check(repo, packet, order, capsule["work_order_sha256"])
    require(scope["candidate_sha256"] == capsule["candidate_sha256"], "Candidate changed before export.")
    with tempfile.TemporaryDirectory(prefix="agents365-verify-") as directory:
        private = Path(directory)
        runner = backend if backend is not None else DockerRunner(private, failure_evidence=failure_evidence)
        runner.ensure_image(capsule["image_id"])
        snapshot = private / "snapshot"
        tree_digest = export(repo, snapshot, scope)
        seconds = min(MAX_SECONDS, capsule["expires_at"] - time.time())
        require(seconds > 0, "Work order expired before isolated execution.")
        result = runner.run(snapshot, capsule["image_id"], capsule["profile"], seconds)
    return {"status": "verification_passed" if result["exit_code"] == 0 else "verification_failed",
            "capsule_sha256": approved_capsule, "candidate_sha256": capsule["candidate_sha256"],
            "snapshot_sha256": tree_digest, "image_id": capsule["image_id"],
            "profile": capsule["profile"], "test_suite_passed": (
                capsule["profile"] == "studio-unit" and result["exit_code"] == 0),
            "runtime": "local_docker_only", **result, "release_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("packet", type=Path)
    common.add_argument("order", type=Path)
    common.add_argument("--repo", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    draft_cli = commands.add_parser("prepare", parents=[common])
    draft_cli.add_argument("--approved-order-digest", required=True)
    draft_cli.add_argument("--image-id", required=True)
    draft_cli.add_argument("--profile", choices=PROFILES, required=True)
    run_cli = commands.add_parser("run", parents=[common])
    run_cli.add_argument("capsule", type=Path)
    run_cli.add_argument("--approved-capsule-digest", required=True)
    args = parser.parse_args(argv)
    try:
        packet, order_doc = load_packet(args.packet), load_packet(args.order)
        require(isinstance(order_doc, dict), "Invalid work-order envelope.")
        order = order_doc.get("work_order")
        if args.command == "prepare":
            result = prepare(args.repo, packet, order, args.approved_order_digest, args.image_id, args.profile)
        else:
            capsule_doc = load_packet(args.capsule)
            require(isinstance(capsule_doc, dict), "Invalid verification envelope.")
            result = run(args.repo, packet, order, capsule_doc.get("capsule"), args.approved_capsule_digest)
    except (RunnerError, InvalidPacket, WorkOrderError) as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 1
    except (UnicodeError, ValueError, OSError, RecursionError):
        print("Rejected: unreadable verification input or Git metadata.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 1 if result["status"] == "verification_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
