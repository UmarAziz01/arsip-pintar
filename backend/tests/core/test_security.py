from datetime import datetime, timedelta, timezone
import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    CurrentUser,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    generate_api_key,
    generate_otp,
    hash_api_key,
    hash_otp,
    hash_password,
    verify_password,
)


# ==========================================
# 1. Pengujian Password Hashing & Verification
# ==========================================
def test_hash_dan_verify_password_sukses():
    plain = "RahasiaNegara123!"
    hashed = hash_password(plain)

    assert hashed != plain
    assert hashed.startswith("$2b$")
    assert verify_password(plain, hashed) is True


def test_verify_password_salah():
    hashed = hash_password("PasswordBenar")
    assert verify_password("PasswordSalah", hashed) is False


@pytest.mark.parametrize(
    "plain, hashed",
    [
        ("", "$2b$12$abcdefghijklmnopqrstuv"),  # Cabang: not plain (empty)
        (None, "$2b$12$abcdefghijklmnopqrstuv"),  # Cabang: not plain (None)
        ("Password123", ""),  # Cabang: not hashed (empty)
        ("Password123", None),  # Cabang: not hashed (None)
    ],
)
def test_verify_password_input_kosong(plain, hashed):
    assert verify_password(plain, hashed) is False


def test_verify_password_format_hash_rusak():
    # Cabang: masuk ke blok except (ValueError, TypeError)
    assert verify_password("Password123", "bukan_format_bcrypt_valid") is False


# ==========================================
# 2. Pengujian API Key
# ==========================================
def test_generate_dan_hash_api_key():
    plain, hashed = generate_api_key()

    assert plain.startswith("Arsip_Pintar_")
    assert len(hashed) == 64  # Panjang standar hex SHA-256
    assert hash_api_key(plain) == hashed


# ==========================================
# 3. Pengujian JWT (Access & Refresh Token)
# ==========================================
def test_access_token_valid():
    token = create_access_token(user_id="usr_001", email="budi@example.com")
    payload = decode_access_token(token)

    assert payload["sub"] == "usr_001"
    assert payload["email"] == "budi@example.com"
    assert payload["type"] == "access"
    assert "exp" in payload
    assert "iat" in payload


def test_refresh_token_valid():
    token = create_refresh_token(user_id="usr_001", email="budi@example.com")
    payload = decode_refresh_token(token)

    assert payload["sub"] == "usr_001"
    assert payload["email"] == "budi@example.com"
    assert payload["type"] == "refresh"


def test_decode_token_tipe_tertukar():
    access_token = create_access_token("usr_001", "budi@example.com")
    refresh_token = create_refresh_token("usr_001", "budi@example.com")

    # Cabang: refresh token dimasukkan ke decode_access_token
    with pytest.raises(ValueError, match="Token bukan access token"):
        decode_access_token(refresh_token)

    # Cabang: access token dimasukkan ke decode_refresh_token
    with pytest.raises(ValueError, match="Token bukan refresh token"):
        decode_refresh_token(access_token)


def test_decode_token_expired():
    # Membuat token yang sudah kedaluwarsa 5 menit lalu
    expired_time = datetime.now(timezone.utc) - timedelta(minutes=5)
    payload = {
        "sub": "usr_001",
        "email": "budi@example.com",
        "exp": int(expired_time.timestamp()),
        "type": "access",
    }
    expired_token = jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(expired_token)


def test_decode_token_invalid_signature():
    token_palsu = jwt.encode(
        {"sub": "usr_001", "type": "access"},
        "kunci_rahasia_salah",
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token_palsu)


# ==========================================
# 4. Pengujian OTP & Dataclass
# ==========================================
def test_generate_otp_default_dan_kustom():
    otp_default = generate_otp()
    assert len(otp_default) == 6
    assert otp_default.isdigit()

    otp_kustom = generate_otp(length=8)
    assert len(otp_kustom) == 8
    assert otp_kustom.isdigit()


def test_hash_otp():
    otp = "123456"
    hashed = hash_otp(otp)

    assert len(hashed) == 64
    assert hashed == hash_otp("123456")
    assert hashed != hash_otp("654321")


def test_dataclass_current_user():
    user = CurrentUser(user_id="usr_1", email="test@mail.com", auth_method="jwt")
    assert user.user_id == "usr_1"
    assert user.auth_method == "jwt"
