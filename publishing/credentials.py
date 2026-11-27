"""Local encrypted credential vault & OAuth 2.0 PKCE helpers with versioned envelope migration.

Security invariants:
  - Encryption master key is stored in a dedicated `0600` file outside git and web static dirs
    (or overridden via `TERRAMIND_VAULT_SECRET` environment variable).
  - Never silently alters existing vault formats:
      * `tmv1:` (default, zero external dependencies): PBKDF2-HMAC-SHA256 (60,000 rounds) +
        HMAC-SHA256 counter-mode stream encryption + Encrypt-then-MAC (`hmac.compare_digest`).
      * `tmv2:` (opt-in vetted AEAD when PyCA `cryptography` is installed): PBKDF2-HMAC-SHA256
        (600,000 OWASP-recommended rounds) + `AES-256-GCM` (`AESGCM`, 16-byte CSPRNG salt,
        12-byte NIST SP 800-38D nonce, explicit AAD `b"terramind-vault-v2"`, 16-byte GCM tag).
  - `decrypt_dict()` transparently reads both `tmv1:` and `tmv2:` based on explicit version prefix.
  - Explicit `migrate_vault_records()` and `rollback_vault_records()` provide atomic SQLite
    re-encryption with `0600` backup snapshots and read-back verification before commit.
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


def _load_aead_aesgcm() -> Any | None:
    """Return PyCA `AESGCM` class if `cryptography` is installed, else None."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore
        return AESGCM
    except ImportError:
        return None


def has_aead_backend() -> bool:
    """Return True if a vetted C/OpenSSL-backed AEAD implementation (`cryptography.AESGCM`) is installed."""
    return _load_aead_aesgcm() is not None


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
    """Authenticated local encryption vault for OAuth tokens & client secrets (`tmv1:` and `tmv2:`)."""

    ENVELOPE_PREFIX = "tmv1:"
    ENVELOPE_V2_PREFIX = "tmv2:"
    V2_AAD = b"terramind-vault-v2"
    V1_KDF_ITERATIONS = 60_000
    V2_KDF_ITERATIONS = 600_000

    def __init__(self, key_file: Path | str, *, envelope_version: str | None = None):
        self.key_file = Path(key_file).resolve()
        # Never silently switch formats: default stays 'tmv1' unless explicitly configured
        configured_ver = str(
            envelope_version or os.environ.get("TERRAMIND_VAULT_FORMAT") or "tmv1"
        ).strip().lower().rstrip(":")
        if configured_ver not in ("tmv1", "tmv2"):
            raise ValueError(f"Unsupported vault envelope_version '{configured_ver}'. Expected 'tmv1' or 'tmv2'.")
        if configured_ver == "tmv2" and not has_aead_backend():
            raise RuntimeError(
                "Vault envelope 'tmv2' (AES-256-GCM) requires the 'cryptography' package "
                "(pip install 'cryptography>=42.0'). Existing 'tmv1:' vault remains fully operational."
            )
        self.envelope_version = configured_ver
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

    @classmethod
    def _derive_keys(cls, master: bytes, salt: bytes) -> tuple[bytes, bytes]:
        dk = hashlib.pbkdf2_hmac("sha256", master, salt, cls.V1_KDF_ITERATIONS, dklen=64)
        return dk[:32], dk[32:]

    @classmethod
    def _derive_v2_aead_key(cls, master: bytes, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", master, salt, cls.V2_KDF_ITERATIONS, dklen=32)

    @staticmethod
    def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
        out = bytearray()
        counter = 0
        while len(out) < length:
            blk = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
            out.extend(blk)
            counter += 1
        return bytes(out[:length])

    @classmethod
    def inspect_envelope_version(cls, token: str | None) -> str:
        if not token or not isinstance(token, str):
            return "empty"
        if token.startswith(cls.ENVELOPE_PREFIX):
            return "tmv1"
        if token.startswith(cls.ENVELOPE_V2_PREFIX):
            return "tmv2"
        return "unknown"

    def encrypt_dict(self, payload: dict[str, Any], *, version: str | None = None) -> str:
        target_ver = str(version or self.envelope_version).strip().lower().rstrip(":")
        plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")

        if target_ver == "tmv2":
            aesgcm_cls = _load_aead_aesgcm()
            if aesgcm_cls is None:
                raise RuntimeError(
                    "Cannot write 'tmv2:' envelope because 'cryptography' (AES-256-GCM) is not installed."
                )
            salt = secrets.token_bytes(16)
            nonce = secrets.token_bytes(12)  # 96-bit NIST SP 800-38D GCM nonce
            key = self._derive_v2_aead_key(self._master_secret, salt)
            ct_with_tag = aesgcm_cls(key).encrypt(nonce, plaintext, self.V2_AAD)
            blob = base64.urlsafe_b64encode(salt + nonce + ct_with_tag).decode("ascii")
            return f"{self.ENVELOPE_V2_PREFIX}{blob}"

        if target_ver != "tmv1":
            raise ValueError(f"Unsupported vault envelope version: {target_ver!r}")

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
        if token.startswith(self.ENVELOPE_V2_PREFIX):
            aesgcm_cls = _load_aead_aesgcm()
            if aesgcm_cls is None:
                raise RuntimeError(
                    "Encrypted credential uses 'tmv2:' (AES-256-GCM), which requires 'cryptography' to decrypt."
                )
            raw = base64.urlsafe_b64decode(token[len(self.ENVELOPE_V2_PREFIX):].encode("ascii"))
            if len(raw) < 16 + 12 + 16:
                raise ValueError("Corrupted tmv2 encrypted credential blob.")
            salt, nonce, ct_with_tag = raw[:16], raw[16:28], raw[28:]
            key = self._derive_v2_aead_key(self._master_secret, salt)
            try:
                plaintext = aesgcm_cls(key).decrypt(nonce, ct_with_tag, self.V2_AAD)
            except Exception as exc:
                raise ValueError("Credential integrity verification failed (AES-GCM tag mismatch).") from exc
            data = json.loads(plaintext.decode("utf-8"))
            return data if isinstance(data, dict) else {}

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


def migrate_vault_records(
    db: Any,
    vault: CredentialVault,
    *,
    target_version: str,
    backup_path: Path | str,
) -> dict[str, Any]:
    """Atomically migrate `platform_accounts.encrypted_credentials` with `0600` rollback backup & roundtrip check."""
    target = str(target_version or "").strip().lower().rstrip(":")
    if target not in ("tmv1", "tmv2"):
        raise ValueError(f"Invalid target_version '{target}'. Expected 'tmv1' or 'tmv2'.")
    if target == "tmv2" and not has_aead_backend():
        raise RuntimeError(
            "Cannot migrate to 'tmv2' (AES-256-GCM) until 'cryptography>=42.0' is installed."
        )

    bkp = Path(backup_path).resolve()
    bkp.parent.mkdir(parents=True, exist_ok=True)

    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT platform, encrypted_credentials, updated_at FROM platform_accounts;"
        ).fetchall()

    snapshot = {
        "schema": "terramind_vault_migration_backup_v1",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target_version": target,
        "accounts": [
            {
                "platform": r["platform"],
                "encrypted_credentials": r["encrypted_credentials"],
                "envelope_version": CredentialVault.inspect_envelope_version(r["encrypted_credentials"]),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ],
    }
    tmp_bkp = bkp.with_suffix(".tmp")
    fd = os.open(str(tmp_bkp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(snapshot, indent=2).encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp_bkp, bkp)
    try:
        os.chmod(bkp, 0o600)
    except OSError:
        pass

    migrated = 0
    skipped_empty = 0
    already_target = 0
    updates: list[tuple[str, str]] = []

    for rec in snapshot["accounts"]:
        tok = rec["encrypted_credentials"]
        if not tok:
            skipped_empty += 1
            continue
        cur_ver = CredentialVault.inspect_envelope_version(tok)
        if cur_ver == target:
            # Verify existing token still decrypts cleanly
            _ = vault.decrypt_dict(tok)
            already_target += 1
            continue
        plain = vault.decrypt_dict(tok)
        new_tok = vault.encrypt_dict(plain, version=target)
        # Mandatory read-back verification before touching SQLite
        if vault.decrypt_dict(new_tok) != plain:
            raise RuntimeError(f"Vault migration read-back mismatch on platform '{rec['platform']}'!")
        updates.append((new_tok, rec["platform"]))
        migrated += 1

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if updates:
        with db.transaction() as conn:
            for new_tok, plat in updates:
                conn.execute(
                    "UPDATE platform_accounts SET encrypted_credentials = ?, updated_at = ? WHERE platform = ?;",
                    (new_tok, now_iso, plat),
                )

    return {
        "target_version": target,
        "backup_path": str(bkp),
        "migrated_count": migrated,
        "already_target_count": already_target,
        "skipped_empty_count": skipped_empty,
        "total_accounts": len(snapshot["accounts"]),
    }


def rollback_vault_records(
    db: Any,
    vault: CredentialVault,
    *,
    backup_path: Path | str,
) -> dict[str, Any]:
    """Atomically restore `platform_accounts.encrypted_credentials` from a verified `0600` migration backup."""
    bkp = Path(backup_path).resolve()
    if not bkp.is_file():
        raise FileNotFoundError(f"Vault migration backup not found: {bkp}")
    snapshot = json.loads(bkp.read_text(encoding="utf-8"))
    if snapshot.get("schema") != "terramind_vault_migration_backup_v1":
        raise ValueError("Invalid vault migration backup schema.")

    accounts = snapshot.get("accounts") or []
    # Pre-validate every non-empty backup token decrypts cleanly BEFORE modifying SQLite
    for rec in accounts:
        tok = rec.get("encrypted_credentials")
        if tok:
            _ = vault.decrypt_dict(tok)

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    restored = 0
    with db.transaction() as conn:
        for rec in accounts:
            conn.execute(
                "UPDATE platform_accounts SET encrypted_credentials = ?, updated_at = ? WHERE platform = ?;",
                (rec.get("encrypted_credentials"), now_iso, rec["platform"]),
            )
            restored += 1

    return {
        "restored_count": restored,
        "backup_path": str(bkp),
    }
