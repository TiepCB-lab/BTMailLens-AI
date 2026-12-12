from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends, Request

from app.config import Settings, get_settings

SESSION_COOKIE_NAME = "btmaillens_session"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_MAX_AGE_SECONDS = 7 * 24 * 3600
_AES_KEY_BYTES = 32
_AES_NONCE_BYTES = 12
_AES_MIN_CIPHERTEXT_BYTES = _AES_NONCE_BYTES + 16


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class TokenEncryptionError(Exception):
    """Raised when AES-256-GCM encryption or decryption fails."""


@dataclass(frozen=True)
class AuthenticatedSession:
    subject: str
    csrf_token: str


def _is_unconfigured_secret(value: str, min_len: int = 16) -> bool:
    stripped = value.strip()
    return len(stripped) < min_len or stripped.startswith("CHANGE_ME")


def _derive_csrf_token(payload: str, secret_key: str) -> str:
    return hmac.new(
        secret_key.encode("utf-8"),
        f"csrf:{payload}".encode(),
        hashlib.sha256,
    ).hexdigest()


def issue_session_cookie_and_csrf(subject: str, secret_key: str) -> tuple[str, str]:
    if _is_unconfigured_secret(secret_key):
        raise AppError(503, "SESSION_AUTH_NOT_CONFIGURED", "Session secret key is not configured.")
    issued_at = int(time.time())
    nonce = secrets.token_urlsafe(16)
    raw_payload = f"{subject}|{issued_at}|{nonce}"
    payload_b64 = base64.urlsafe_b64encode(raw_payload.encode("utf-8")).decode("ascii")
    sig = hmac.new(
        secret_key.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    csrf_token = _derive_csrf_token(payload_b64, secret_key)
    return f"{payload_b64}.{sig}", csrf_token


def verify_session_cookie(cookie_value: str, secret_key: str) -> AuthenticatedSession:
    if _is_unconfigured_secret(secret_key):
        raise AppError(503, "SESSION_AUTH_NOT_CONFIGURED", "Session secret key is not configured.")
    parts = cookie_value.split(".", maxsplit=1)
    if len(parts) != 2:
        raise AppError(401, "UNAUTHENTICATED", "Valid session authentication is required.")
    payload_b64, provided_sig = parts
    expected_sig = hmac.new(
        secret_key.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise AppError(401, "UNAUTHENTICATED", "Valid session authentication is required.")
    try:
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        subject, issued_str, _nonce = decoded.split("|", maxsplit=2)
        issued_at = int(issued_str)
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise AppError(401, "UNAUTHENTICATED", "Valid session authentication is required.") from exc

    now = int(time.time())
    if issued_at > now + 60 or (now - issued_at) > SESSION_MAX_AGE_SECONDS:
        raise AppError(401, "SESSION_EXPIRED", "Session has expired; please sign in again.")

    return AuthenticatedSession(
        subject=subject,
        csrf_token=_derive_csrf_token(payload_b64, secret_key),
    )


def require_browser_session(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthenticatedSession:
    cookie_val = request.cookies.get(SESSION_COOKIE_NAME)
    if not cookie_val:
        raise AppError(401, "UNAUTHENTICATED", "Authentication is required.")
    return verify_session_cookie(cookie_val, settings.session_secret_key)


def require_browser_csrf(
    request: Request,
    session: AuthenticatedSession = Depends(require_browser_session),
) -> AuthenticatedSession:
    csrf_header = request.headers.get(CSRF_HEADER_NAME, "")
    if not csrf_header or not secrets.compare_digest(csrf_header, session.csrf_token):
        raise AppError(403, "CSRF_VALIDATION_FAILED", "Missing or invalid CSRF token.")
    return session


def require_internal_service_token(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    configured = settings.internal_service_token.strip()
    if _is_unconfigured_secret(configured):
        raise AppError(
            503,
            "SERVICE_AUTH_NOT_CONFIGURED",
            "Internal service authentication is not configured.",
        )

    auth_header = request.headers.get("Authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppError(401, "INTERNAL_AUTH_REQUIRED", "Bearer service token is required.")

    if not hmac.compare_digest(token.strip().encode("utf-8"), configured.encode("utf-8")):
        raise AppError(403, "INVALID_SERVICE_TOKEN", "Invalid internal service token.")


def _decode_aes_key(key_b64: str) -> bytes:
    stripped = key_b64.strip()
    if not stripped or stripped.startswith("CHANGE_ME"):
        msg = "Token encryption key is missing or unconfigured."
        raise TokenEncryptionError(msg)
    padded = stripped + "=" * (-len(stripped) % 4)
    try:
        key = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        msg = "Token encryption key is not valid Base64."
        raise TokenEncryptionError(msg) from exc
    if len(key) != _AES_KEY_BYTES:
        msg = f"AES-256-GCM key must decode to {_AES_KEY_BYTES} bytes."
        raise TokenEncryptionError(msg)
    return key


def encrypt_secret(plaintext: str, key_b64: str) -> str:
    if not plaintext:
        msg = "Cannot encrypt empty secret."
        raise TokenEncryptionError(msg)
    key = _decode_aes_key(key_b64)
    nonce = os.urandom(_AES_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(encoded_ciphertext: str, key_b64: str) -> str:
    key = _decode_aes_key(key_b64)
    padded = encoded_ciphertext.strip() + "=" * (-len(encoded_ciphertext.strip()) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        msg = "Encrypted payload is not valid Base64."
        raise TokenEncryptionError(msg) from exc
    if len(raw) < _AES_MIN_CIPHERTEXT_BYTES:
        msg = "Encrypted payload is truncated or malformed."
        raise TokenEncryptionError(msg)
    nonce, payload = raw[:_AES_NONCE_BYTES], raw[_AES_NONCE_BYTES:]
    try:
        decrypted = AESGCM(key).decrypt(nonce, payload, None)
    except InvalidTag as exc:
        msg = "Encrypted payload failed AES-GCM integrity check."
        raise TokenEncryptionError(msg) from exc
    return decrypted.decode("utf-8")


def mask_email(email: str) -> str:
    local, sep, domain = email.partition("@")
    if not sep or not local or not domain:
        return "***"
    prefix = local[0]
    return f"{prefix}***@{domain}"
