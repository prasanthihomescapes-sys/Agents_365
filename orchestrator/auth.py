"""Domain-scoped Ed25519 capability tokens, verified principals, and protected credential I/O."""
from __future__ import annotations

import base64
import json
import os
import socket
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

TOKEN_PREFIX = "a365v1"
VALID_DOMAINS = frozenset({"personal", "business"})

SCOPE_PUBLISH = "publish"
SCOPE_ADAPTER_CONTROL = "adapter:control"
SCOPE_REVIEW = "review"
SCOPE_PROMOTE = "rule:promote"
SCOPE_REVOKE = "rule:revoke"
SCOPE_MEMORY = "memory:write"

ALL_SCOPES = frozenset({
    SCOPE_PUBLISH,
    SCOPE_ADAPTER_CONTROL,
    SCOPE_REVIEW,
    SCOPE_PROMOTE,
    SCOPE_REVOKE,
    SCOPE_MEMORY,
})

OWNER_SCOPES = (
    SCOPE_ADAPTER_CONTROL,
    SCOPE_REVIEW,
    SCOPE_PROMOTE,
    SCOPE_REVOKE,
    SCOPE_MEMORY,
)

MAX_CLOCK_SKEW_SECONDS = 30.0
MAX_TOKEN_BYTES = 8192
DB_KEY_BYTES = 32


class AuthError(ValueError):
    """Raised when authentication, signature, scope, or domain verification fails."""


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    if not isinstance(data, str) or not data:
        raise AuthError("Malformed base64url segment")
    padding = "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode((data + padding).encode("ascii"))
    except Exception as exc:
        raise AuthError("Invalid base64url encoding") from exc


def _canonical_json(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


@dataclass(frozen=True)
class Principal:
    """Cryptographically verified caller or owner principal bound to one client and domain."""

    id: str
    client: str
    domain: str
    role: str
    subject: str
    scopes: tuple[str, ...]
    kinds: tuple[str, ...]
    key_id: str
    issued_at: float
    expires_at: float
    token_id: str
    token: str = ""

    def __repr__(self) -> str:
        return (
            f"Principal(id={self.id!r}, client={self.client!r}, domain={self.domain!r}, "
            f"role={self.role!r}, scopes={self.scopes!r}, key_id={self.key_id!r})"
        )


def generate_domain_keypair(key_id: str) -> tuple[Ed25519PrivateKey, Ed25519PublicKey, bytes, bytes]:
    """Generate an Ed25519 keypair and return (priv, pub, priv_pem, pub_pem)."""
    if not key_id or not isinstance(key_id, str):
        raise AuthError("key_id is required")
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv, pub, priv_pem, pub_pem


def generate_db_key() -> bytes:
    """Generate a fresh 32-byte key for SQLCipher database encryption."""
    return os.urandom(DB_KEY_BYTES)


def normalize_db_key(db_key: bytes | str) -> str:
    """Validate a 32-byte raw or 64-char hex SQLCipher key and return lowercase hex."""
    if isinstance(db_key, bytes):
        if len(db_key) != DB_KEY_BYTES:
            raise AuthError(f"Database key must be exactly {DB_KEY_BYTES} bytes")
        return db_key.hex()
    if isinstance(db_key, str):
        cleaned = db_key.strip()
        try:
            raw = bytes.fromhex(cleaned)
        except ValueError as exc:
            raise AuthError("Database key must be valid hex") from exc
        if len(raw) != DB_KEY_BYTES:
            raise AuthError(f"Database key must be exactly {DB_KEY_BYTES} bytes")
        return raw.hex()
    raise AuthError("Database encryption key is required")


def load_public_key_pem(pem_bytes: bytes | str) -> Ed25519PublicKey:
    data = pem_bytes.encode("utf-8") if isinstance(pem_bytes, str) else pem_bytes
    key = serialization.load_pem_public_key(data)
    if not isinstance(key, Ed25519PublicKey):
        raise AuthError("Public key must be Ed25519")
    return key


def load_private_key_pem(pem_bytes: bytes | str) -> Ed25519PrivateKey:
    data = pem_bytes.encode("utf-8") if isinstance(pem_bytes, str) else pem_bytes
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise AuthError("Private key must be Ed25519")
    return key


def mint_token(
    private_key: Ed25519PrivateKey,
    *,
    key_id: str,
    client: str,
    domain: str,
    role: str,
    subject: str,
    scopes: Iterable[str],
    kinds: Iterable[str] = (),
    ttl_seconds: float = 3600.0,
    now: float | None = None,
) -> str:
    """Mint a signed Ed25519 capability token."""
    if domain not in VALID_DOMAINS:
        raise AuthError(f"Invalid domain: {domain}")
    if not key_id or not client or not role or not subject:
        raise AuthError("key_id, client, role, and subject are required")
    scope_list = sorted(set(scopes))
    if not scope_list or not set(scope_list) <= ALL_SCOPES:
        raise AuthError("Invalid or empty scopes")
    kind_list = sorted(set(kinds))
    if SCOPE_PUBLISH in scope_list and not kind_list:
        raise AuthError("Publish tokens must bind at least one allowed signal kind")
    issued = time.time() if now is None else float(now)
    expires = issued + float(ttl_seconds)
    claims = {
        "v": 1,
        "jti": uuid.uuid4().hex,
        "kid": key_id,
        "client": client,
        "domain": domain,
        "role": role,
        "sub": subject,
        "scopes": scope_list,
        "kinds": kind_list,
        "iat": issued,
        "exp": expires,
    }
    payload_b64 = _b64u_encode(_canonical_json(claims))
    signing_input = f"{TOKEN_PREFIX}.{payload_b64}".encode("ascii")
    sig_b64 = _b64u_encode(private_key.sign(signing_input))
    return f"{TOKEN_PREFIX}.{payload_b64}.{sig_b64}"


class DomainVerifier:
    """Verifies signed capability tokens against public keys scoped to one (client, domain)."""

    def __init__(self, client: str, domain: str, public_keys: Mapping[str, Ed25519PublicKey]):
        if not client or not isinstance(client, str):
            raise AuthError("Client ID required for verifier")
        if domain not in VALID_DOMAINS:
            raise AuthError(f"Invalid domain: {domain}")
        if not public_keys:
            raise AuthError("At least one domain-scoped public key is required")
        keys: dict[str, Ed25519PublicKey] = {}
        for kid, key in public_keys.items():
            if not kid or not isinstance(key, Ed25519PublicKey):
                raise AuthError("Public keys must map non-empty key IDs to Ed25519PublicKey")
            keys[kid] = key
        self.client = client
        self.domain = domain
        self._public_keys = keys

    @classmethod
    def from_pem_map(cls, client: str, domain: str, pem_map: Mapping[str, bytes | str]) -> "DomainVerifier":
        return cls(client, domain, {kid: load_public_key_pem(pem) for kid, pem in pem_map.items()})

    @classmethod
    def from_path(cls, client: str, domain: str, path: str | Path) -> "DomainVerifier":
        """Load domain public keys from a JSON file ({kid: pem}) or directory of *.pub/*.pem files."""
        target = Path(path)
        if not target.exists():
            raise AuthError(f"Public key path does not exist: {target}")
        pem_map: dict[str, bytes | str] = {}
        if target.is_file():
            raw = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not raw:
                raise AuthError("Public key JSON must be a non-empty object mapping key_id to PEM")
            for kid, pem in raw.items():
                pem_map[str(kid)] = pem
        elif target.is_dir():
            for child in sorted(target.iterdir()):
                if child.is_file() and child.suffix in {".pub", ".pem"}:
                    pem_map[child.stem] = child.read_bytes()
        else:
            raise AuthError(f"Unsupported public key path: {target}")
        return cls.from_pem_map(client, domain, pem_map)

    def verify(
        self,
        token: str,
        *,
        required_scope: str | None = None,
        required_kind: str | None = None,
        now: float | None = None,
    ) -> Principal:
        if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_BYTES:
            raise AuthError("Valid signed capability token required")
        parts = token.strip().split(".")
        if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
            raise AuthError("Malformed capability token")
        _, payload_b64, sig_b64 = parts
        payload_bytes = _b64u_decode(payload_b64)
        sig_bytes = _b64u_decode(sig_b64)
        try:
            claims = json.loads(payload_bytes.decode("utf-8"))
        except Exception as exc:
            raise AuthError("Invalid token payload JSON") from exc
        if not isinstance(claims, dict) or claims.get("v") != 1:
            raise AuthError("Unsupported token version or payload")
        kid = claims.get("kid")
        if not isinstance(kid, str) or kid not in self._public_keys:
            raise AuthError("Unknown or unauthorized signing key for this domain")
        signing_input = f"{TOKEN_PREFIX}.{payload_b64}".encode("ascii")
        try:
            self._public_keys[kid].verify(sig_bytes, signing_input)
        except InvalidSignature as exc:
            raise AuthError("Invalid token signature") from exc

        token_client = claims.get("client")
        token_domain = claims.get("domain")
        role = claims.get("role")
        subject = claims.get("sub")
        jti = claims.get("jti")
        scopes = claims.get("scopes")
        kinds = claims.get("kinds", [])
        iat = claims.get("iat")
        exp = claims.get("exp")

        if token_client != self.client:
            raise AuthError("Token client mismatch")
        if token_domain != self.domain:
            raise AuthError("Token domain mismatch")
        if not isinstance(role, str) or not role or not isinstance(subject, str) or not subject:
            raise AuthError("Token missing role or subject")
        if not isinstance(jti, str) or not jti:
            raise AuthError("Token missing jti")
        if not isinstance(scopes, list) or not scopes or not all(isinstance(s, str) and s in ALL_SCOPES for s in scopes):
            raise AuthError("Token has invalid scopes")
        if not isinstance(kinds, list) or not all(isinstance(k, str) and k for k in kinds):
            raise AuthError("Token has invalid kinds")
        if not isinstance(iat, (int, float)) or not isinstance(exp, (int, float)) or exp <= iat:
            raise AuthError("Token has invalid timestamps")

        current = time.time() if now is None else float(now)
        if current >= exp:
            raise AuthError("Token expired")
        if iat > current + MAX_CLOCK_SKEW_SECONDS:
            raise AuthError("Token not yet valid")
        if required_scope is not None and required_scope not in scopes:
            raise AuthError(f"Token missing required scope: {required_scope}")
        if required_kind is not None and required_kind not in kinds:
            raise AuthError(f"Token not authorized for signal kind: {required_kind}")

        return Principal(
            id=f"{role}:{subject}",
            client=token_client,
            domain=token_domain,
            role=role,
            subject=subject,
            scopes=tuple(sorted(set(scopes))),
            kinds=tuple(sorted(set(kinds))),
            key_id=kid,
            issued_at=float(iat),
            expires_at=float(exp),
            token_id=jti,
            token=token.strip(),
        )

    def verify_principal(
        self,
        principal: Principal,
        *,
        required_scope: str,
        required_kind: str | None = None,
        now: float | None = None,
    ) -> Principal:
        """Fail-closed verification of a Principal object against this domain's public keys."""
        if not isinstance(principal, Principal):
            raise AuthError("Verified Principal object required; raw string identities are forbidden")
        verified = self.verify(
            principal.token,
            required_scope=required_scope,
            required_kind=required_kind,
            now=now,
        )
        if (
            verified.id != principal.id
            or verified.client != principal.client
            or verified.domain != principal.domain
            or verified.role != principal.role
            or verified.subject != principal.subject
            or verified.key_id != principal.key_id
            or verified.token_id != principal.token_id
        ):
            raise AuthError("Principal claims do not match signed token")
        return verified


def _check_protected_permissions(path: Path) -> None:
    if not path.exists() or not path.is_file():
        raise AuthError(f"Protected credential file not found: {path}")
    if os.name == "posix":
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise AuthError(f"Credential file {path} has overly permissive mode {oct(mode)}; must be 0o600 or stricter")


def write_protected_file(path: str | Path, content: str | bytes) -> Path:
    """Atomically create/overwrite a 0o600 credential file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(target, flags, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    if os.name == "posix":
        os.chmod(target, 0o600)
    return target


def load_token_from_file(path: str | Path) -> str:
    target = Path(path)
    _check_protected_permissions(target)
    token = target.read_text(encoding="utf-8").strip()
    if not token or len(token) > MAX_TOKEN_BYTES:
        raise AuthError("Invalid token file content")
    return token


def load_token_from_socket(socket_path: str | Path, timeout: float = 5.0) -> str:
    sock_path = str(socket_path)
    if not hasattr(socket, "AF_UNIX"):
        raise AuthError("Unix domain sockets are not supported on this platform")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(sock_path)
        chunks = []
        total = 0
        while total <= MAX_TOKEN_BYTES:
            data = conn.recv(4096)
            if not data:
                break
            chunks.append(data)
            total += len(data)
        if total > MAX_TOKEN_BYTES:
            raise AuthError("Token from socket exceeds maximum size")
        token = b"".join(chunks).decode("utf-8").strip()
    if not token:
        raise AuthError("Empty token received from socket")
    return token


def load_db_key_from_file(path: str | Path) -> str:
    target = Path(path)
    _check_protected_permissions(target)
    return normalize_db_key(target.read_text(encoding="utf-8"))
