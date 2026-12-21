"""Autentikasi PRD-aligned: JWT (web) + API Key (ekstensi).

Web (PRD F-AUTH-02): login dengan email + password → JWT (HS256).
Ekstensi (PRD F-AUTH-03): API Token jangka panjang di header
``Authorization: Bearer <API_KEY>``.

Dua-duanya menghasilkan ``CurrentUser`` dengan ``user_id`` UUID dan
``auth_method`` sehingga router bisa tahu apakah request datang dari
web atau ekstensi (berguna untuk kolom ``sumber_upload``).
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt

from app.core.config import settings


@dataclass
class CurrentUser:
    user_id: str
    email: str
    auth_method: str  # "jwt" atau "api_key"


def hash_password(plain: str) -> str:
    """PRD F-AUTH-01: hashing sandi."""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def hash_api_key(raw_key: str) -> str:
    """API Key disimpan sebagai hash SHA-256 di tabel ``api_keys``.

    Plain key hanya dikirim sekali ke user saat generation, dan dipakai
    oleh ekstensi. Server tidak menyimpan plain key — hanya hash."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str]:
    """Return (plain_key, hashed_key). Plain key = 40 char token."""
    plain = "Arsip_Pintar_" + secrets.token_urlsafe(32)
    return plain, hash_api_key(plain)


def create_access_token(user_id: str, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRES_MIN)).timestamp()),
        "type": "access",
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(user_id: str, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_REFRESH_TOKEN_EXPIRES_MIN)).timestamp()),
        "type": "refresh",
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode + verify JWT. Raise ``ValueError`` kalau invalid/expired."""
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    if payload.get("type") != "access":
        raise ValueError("Token bukan access token")
    return payload


def decode_refresh_token(token: str) -> dict:
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    if payload.get("type") != "refresh":
        raise ValueError("Token bukan refresh token")
    return payload


def generate_otp(length: int = 6) -> str:
    """Generate numeric OTP cryptographically secure."""
    return "".join(secrets.choice("0123456789") for _ in range(length))


def hash_otp(otp: str) -> str:
    """Hash OTP sebelum disimpan ke DB (SHA-256)."""
    return hashlib.sha256(otp.encode("utf-8")).hexdigest()