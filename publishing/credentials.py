"""Local encrypted credential vault & OAuth 2.0 PKCE helpers (stdlib-only, zero external crypto deps).

Security invariants:
  - Encryption master key is stored in a dedicated `0600` file outside git and web static dirs
    (or overridden via `TERRAMIND_VAULT_SECRET` environment variable).
  - Uses PBKDF2-HMAC-SHA256 key derivation + SHA-256 counter-mode stream encryption + Encrypt-then-MAC
    HMAC-SHA256 integrity verification with a fresh 16-byte random salt & 16-byte random nonce per write.
  - Decrypted tokens are kept strictly server-side — NEVER logged and NEVER returned to frontend JS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class OAuthPKCE:
    state: str
    code_verifier: str
    code_challenge: str
    code_challenge_method: str = "S256"


def create_pkce_pair() -> OAuthPKCE:
    """Generate RFC 7636 PKCE state, code_verifier, and S256 code_challenge."""
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return OAuthPKCE(state=state, code_verifier=verifier, code_challenge=challenge)


class CredentialVault:
    """Authenticated local encryption vault for OAuth tokens & client secrets."""

    ENVELOPE_PREFIX = "tmv1:"

    def __init__(self, key_file: Path | str):
        self.key_file = Path(key_file).resolve()
        self._master_secret = self._load_or_create_master_key()

    def _load_or_create_master_key(self) -> bytes:
        env_secret = os.environ.get("TERRAMIND_VAULT_SECRET", "").strip()
        if env_secret:
            return hashlib.sha256(env_secret.encode("utf-8")).digest()
        self.key_file.parent.mkdir(parents=True, exist_ok=True)
        if self.key_file.is_file():
            raw = self.key_file.read_bytes().strip()
            if len(raw) >= 32:
                return hashlib.sha256(raw).digest()
        generated = secrets.token_hex(32).encode("ascii")
        # Write atomically with restrictive 0600 permissions
        tmp = self.key_file.with_suffix(".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, generated)
        finally:
            os.close(fd)
        tmp.replace(self.key_file)
        try:
            os.chmod(self.key_file, 0o600)
        except OSError:
            pass
        return hashlib.sha256(generated).digest()

    @staticmethod
    def _derive_keys(master: bytes, salt: bytes) -> tuple[bytes, bytes]:
        dk = hashlib.pbkdf2_hmac("sha256", master, salt, 60_000, dklen=64)
        return dk[:32], dk[32:]

    @staticmethod
    def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
        out = bytearray()
        counter = 0
        while len(out) < length:
            blk = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
            out.extend(blk)
            counter += 1
        return bytes(out[:length])

    def encrypt_dict(self, payload: dict[str, Any]) -> str:
        plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        enc_key, mac_key = self._derive_keys(self._master_secret, salt)
        ks = self._keystream(enc_key, nonce, len(plaintext))
        ciphertext = bytes(a ^ b for a, b in zip(plaintext, ks))
        tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
        blob = base64.urlsafe_b64encode(salt + nonce + tag + ciphertext).decode("ascii")
        return f"{self.ENVELOPE_PREFIX}{blob}"

    def decrypt_dict(self, token: str | None) -> dict[str, Any]:
        if not token or not isinstance(token, str):
            return {}
        if not token.startswith(self.ENVELOPE_PREFIX):
            raise ValueError("Unsupported encrypted credential envelope format.")
        raw = base64.urlsafe_b64decode(token[len(self.ENVELOPE_PREFIX):].encode("ascii"))
        if len(raw) < 64:
            raise ValueError("Corrupted encrypted credential blob.")
        salt, nonce, tag, ciphertext = raw[:16], raw[16:32], raw[32:64], raw[64:]
        enc_key, mac_key = self._derive_keys(self._master_secret, salt)
        expected_tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            raise ValueError("Credential integrity verification failed (MAC mismatch).")
        ks = self._keystream(enc_key, nonce, len(ciphertext))
        plaintext = bytes(a ^ b for a, b in zip(ciphertext, ks))
        data = json.loads(plaintext.decode("utf-8"))
        return data if isinstance(data, dict) else {}

    @staticmethod
    def is_expired(expires_at_iso: str | None, *, leeway_seconds: int = 120) -> bool:
        if not expires_at_iso:
            return False
        try:
            dt = datetime.fromisoformat(expires_at_iso.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return datetime.now(timezone.utc) + timedelta(seconds=leeway_seconds) >= dt
        except ValueError:
            return False

    @staticmethod
    def compute_expiry_iso(expires_in_seconds: int | float | None) -> str | None:
        if expires_in_seconds is None:
            return None
        try:
            sec = max(0.0, float(expires_in_seconds))
        except (TypeError, ValueError):
            return None
        return (datetime.now(timezone.utc) + timedelta(seconds=sec)).isoformat()
