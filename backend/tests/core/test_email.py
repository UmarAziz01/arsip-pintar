from email.message import EmailMessage
from unittest.mock import AsyncMock
import aiosmtplib
import pytest

from app.core import email as email_mod
from app.core.config import settings
from app.core.email import send_email_otp, send_otp_email


@pytest.fixture
def setup_smtp_settings(monkeypatch):
    monkeypatch.setattr(settings, "PROJECT_NAME", "Arsip Pintar")
    monkeypatch.setattr(settings, "SMTP_FROM_NAME", "Admin Arsip")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "noreply@arsip.id")
    monkeypatch.setattr(settings, "SMTP_HOST", "://example.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USER", "user_smtp")
    monkeypatch.setattr(settings, "SMTP_PASS", "pass_smtp")
    monkeypatch.setattr(settings, "SMTP_SECURE", False)


# ==========================================
# 1. Pengujian send_otp_email (STARTTLS / Port 587)
# ==========================================
@pytest.mark.asyncio
async def test_send_otp_email_starttls_dan_konten(mocker, setup_smtp_settings):
    mock_send = mocker.patch("app.core.email.aiosmtplib.send", new_callable=AsyncMock)

    await send_otp_email(to_email="mahasiswa@kampus.ac.id", otp_code="849201")

    mock_send.assert_awaited_once()
    args, kwargs = mock_send.call_args

    # Verifikasi objek EmailMessage
    msg: EmailMessage = args[0]
    assert isinstance(msg, EmailMessage)
    assert msg["From"] == "Admin Arsip <noreply@arsip.id>"
    assert msg["To"] == "mahasiswa@kampus.ac.id"
    assert msg["Subject"] == "Kode OTP Aktivasi Akun - Arsip Pintar"

    # Verifikasi isi HTML mengandung OTP & purpose default
    html_part = msg.get_body(preferencelist=("html",))
    html_str = html_part.get_content()
    assert "849201" in html_str
    assert "Aktivasi Akun" in html_str

    # Verifikasi parameter koneksi STARTTLS (SMTP_SECURE=False)
    assert kwargs["hostname"] == "://example.com"
    assert kwargs["port"] == 587
    assert kwargs["username"] == "user_smtp"
    assert kwargs["password"] == "pass_smtp"
    assert kwargs["start_tls"] is True
    assert kwargs["use_tls"] is False


# ==========================================
# 2. Pengujian send_otp_email (SSL/TLS / Port 465)
# ==========================================
@pytest.mark.asyncio
async def test_send_otp_email_ssl_tls_dan_custom_purpose(mocker, setup_smtp_settings, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_PORT", 465)
    monkeypatch.setattr(settings, "SMTP_SECURE", True)
    mock_send = mocker.patch("app.core.email.aiosmtplib.send", new_callable=AsyncMock)

    await send_otp_email(
        to_email="dosen@kampus.ac.id",
        otp_code="112233",
        purpose="Reset Password",
    )

    args, kwargs = mock_send.call_args
    msg: EmailMessage = args[0]
    assert msg["Subject"] == "Kode OTP Reset Password - Arsip Pintar"
    assert "Reset Password" in msg.get_body(preferencelist=("html",)).get_content()

    # Verifikasi parameter koneksi SSL (SMTP_SECURE=True)
    assert kwargs["port"] == 465
    assert kwargs["start_tls"] is False
    assert kwargs["use_tls"] is True


# ==========================================
# 3. Pengujian Error SMTP & Fungsi Alias
# ==========================================
@pytest.mark.asyncio
async def test_send_otp_email_gagal_smtp(mocker, setup_smtp_settings):
    mocker.patch(
        "app.core.email.aiosmtplib.send",
        new_callable=AsyncMock,
        side_effect=aiosmtplib.SMTPException("Koneksi SMTP ditolak"),
    )

    with pytest.raises(aiosmtplib.SMTPException, match="Koneksi SMTP ditolak"):
        await send_otp_email("user@kampus.ac.id", "999000")


@pytest.mark.asyncio
async def test_send_email_otp_alias(mocker):
    mock_utama = mocker.patch("app.core.email.send_otp_email", new_callable=AsyncMock)

    await send_email_otp(to_email="ali@kampus.ac.id", otp="554433", purpose="Login Baru")

    mock_utama.assert_awaited_once_with(
        to_email="ali@kampus.ac.id",
        otp_code="554433",
        purpose="Login Baru",
    )
