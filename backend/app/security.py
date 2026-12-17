"""Seguridad: hashing bcrypt, JWT (access+refresh), TOTP 2FA (RFC 6238)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import settings

# ---------------------------------------------------------------- passwords

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except ValueError:
        return False


def generate_password(length: int = 16) -> str:
    return secrets.token_urlsafe(length)[:length]


# ---------------------------------------------------------------- JWT

def _encode(payload: dict, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    data = dict(payload)
    data.update({"iat": now, "exp": now + expires_delta,
                 "jti": secrets.token_hex(16)})
    return jwt.encode(data, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: str, company_id: str | None, role: str,
                        imp_company_id: str | None = None) -> str:
    """Emite el JWT de acceso.

    ``imp_company_id`` (claim ``imp``) solo lo usa el endpoint de suplantación
    (Fase 28): marca la empresa objetivo de la sesión. ``get_current_user``
    valida la claim contra BD — nunca se confía en las claims de rol/cid por
    sí solas.
    """
    payload = {"sub": user_id, "cid": company_id, "role": role,
               "typ": "access"}
    if imp_company_id is not None:
        payload["imp"] = imp_company_id
    return _encode(payload,
                   timedelta(minutes=settings.access_token_expire_minutes))


def create_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def refresh_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def decode_access_token(token: str) -> dict:
    """Lanza jwt.InvalidTokenError si es inválido/expirado."""
    return jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])


# ---------------------------------------------------------------- TOTP 2FA

_TOTP_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def generate_totp_secret() -> str:
    """Base32 de 20 bytes (160 bits), estándar para Google Authenticator."""
    raw = secrets.token_bytes(20)
    b32 = base64.b32encode(raw).decode().rstrip("=")
    return b32


def _base32_decode(secret: str) -> bytes:
    pad = "=" * ((8 - len(secret) % 8) % 8)
    return base64.b32decode(secret.upper() + pad)


def totp_code(secret: str, timestep: int = 30, t: float | None = None) -> str:
    key = _base32_decode(secret)
    counter = int((t if t is not None else time.time()) // timestep)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    otp = truncated % 1_000_000
    return f"{otp:06d}"


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    """Acepta el código actual ±`window` pasos para tolerar drift de reloj."""
    if not code or not code.isdigit() or len(code) != 6:
        return False
    now = time.time()
    for offset in range(-window, window + 1):
        t = now + offset * 30
        if hmac.compare_digest(totp_code(secret, t=t), code):
            return True
    return False


def totp_provisioning_uri(secret: str, account: str, issuer: str = "FinanzaPro") -> str:
    from urllib.parse import quote
    label = quote(account)
    iss = quote(issuer)
    return f"otpauth://totp/{iss}:{label}?secret={secret}&issuer={iss}"


# ---------------------------------------------------------------- misc

def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a or "", b or "")