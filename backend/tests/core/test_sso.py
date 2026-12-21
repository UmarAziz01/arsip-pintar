"""Test untuk modul SSO (OIDC Authorization Code + PKCE).

Fokus: konfigurasi (env + override file), PKCE, state terenkripsi, handoff
sekali-pakai, validasi domain, dan proteksi open-redirect.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import sso as sso_mod
from app.core.sso import (
    SsoConfig,
    SsoError,
    allowed_frontend_origins,
    build_authorize_url,
    build_state,
    consume_handoff,
    create_handoff,
    domain_allowed,
    extract_identity,
    get_sso_config,
    mask_secret,
    pkce_pair,
    read_state,
    reset_sso_overrides,
    safe_frontend_redirect,
    safe_return_path,
    save_sso_overrides,
)


# ── Fixture: konfigurasi override di file sementara ─────────────────────
@pytest.fixture
def sso_config_file(tmp_path: Path, monkeypatch):
    """Arahkan SSO_CONFIG_FILE ke file sementara & reset cache."""
    path = tmp_path / "sso_config.json"
    monkeypatch.setattr(sso_mod.settings, "SSO_CONFIG_FILE", str(path))
    monkeypatch.setattr(sso_mod, "_config_cache", None)
    yield path
    monkeypatch.setattr(sso_mod, "_config_cache", None)


# ==========================================
# 1. PKCE + state
# ==========================================
def test_pkce_pair_challenge_sesuai_s256():
    import base64
    import hashlib

    verifier, challenge = pkce_pair()
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    assert verifier != challenge
    assert challenge == expected
    assert "=" not in verifier and "=" not in challenge


def test_build_state_terenkripsi_dan_bisa_dibaca():
    state = build_state("nonce-123", "verifier-abc", "https://fe.example.com/sso/callback")
    data = read_state(state)

    assert data["n"] == "nonce-123"
    assert data["v"] == "verifier-abc"
    assert data["r"] == "https://fe.example.com/sso/callback"
    # code_verifier tidak boleh bocor di plaintext state.
    assert "verifier-abc" not in state


def test_read_state_ditolak_kapan_tidak_valid():
    with pytest.raises(SsoError):
        read_state("bukan-state-yang-valid")


def test_read_state_ditolak_kapan_rusak():
    state = build_state("n", "v", "https://fe.example.com/sso/callback")
    with pytest.raises(SsoError):
        read_state(state[:-4] + "AAAA")


# ==========================================
# 2. Handoff sekali-pakai
# ==========================================
def test_handoff_hanya_bisa_dipakai_satu_kali():
    code = create_handoff({"access_token": "a", "refresh_token": "r"})

    first = consume_handoff(code)
    assert first is not None
    assert first["access_token"] == "a"

    # Kode yang sama tidak boleh bisa dipakai lagi.
    assert consume_handoff(code) is None


def test_handoff_kode_asing_ditolak():
    assert consume_handoff("kode-yang-tidak-pernah-dibuat") is None


# ==========================================
# 3. Extract identity dari userinfo
# ==========================================
def test_extract_identity_dari_userinfo_lengkap():
    email, nama, subject = extract_identity(
        {"email": "Budi@Example.COM", "name": "Budi Santoso", "sub": "abc123"}
    )

    assert email == "budi@example.com"
    assert nama == "Budi Santoso"
    assert subject == "abc123"


def test_extract_identity_fallback_ke_preferred_username():
    email, nama, _ = extract_identity({"preferred_username": "budi@example.com"})

    assert email == "budi@example.com"
    assert nama  # nama fallback dari bagian email


def test_extract_identity_tanpa_email_ditolak():
    with pytest.raises(SsoError):
        extract_identity({"name": "Tanpa Email"})


def test_extract_identity_email_belum_verifikasi_ditolak():
    with pytest.raises(SsoError):
        extract_identity({"email": "budi@example.com", "email_verified": False})


# ==========================================
# 4. Filter domain
# ==========================================
def test_domain_kosong_menerima_semua():
    cfg = SsoConfig(allowed_domains=[])
    assert domain_allowed(cfg, "budi@apa.com") is True


def test_domain_terbatas_hanya_menerima_domain_terdaftar():
    cfg = SsoConfig(allowed_domains=["uin.ac.id"])

    assert domain_allowed(cfg, "budi@uin.ac.id") is True
    assert domain_allowed(cfg, "budi@gmail.com") is False


def test_domain_normalisasi_membuang_tanda_at():
    cfg = SsoConfig(allowed_domains=["@uin.ac.id"])
    assert domain_allowed(cfg, "budi@uin.ac.id") is True


# ==========================================
# 5. Proteksi open-redirect
# ==========================================
def test_safe_frontend_redirect_menolak_origin_asing():
    with pytest.raises(SsoError):
        safe_frontend_redirect("https://penyerang.example.com/steal")


def test_safe_frontend_redirect_menerima_origin_terdaftar(monkeypatch):
    monkeypatch.setattr(
        sso_mod.settings, "FRONTEND_URL", "https://fe.example.com", raising=False
    )
    monkeypatch.setattr(
        sso_mod.settings, "CORS_ORIGINS", "https://fe.example.com", raising=False
    )

    target = "https://fe.example.com/sso/callback"
    assert safe_frontend_redirect(target) == target


def test_safe_frontend_redirect_tanpa_argumen_pakai_default(monkeypatch):
    monkeypatch.setattr(
        sso_mod.settings, "FRONTEND_URL", "https://fe.example.com", raising=False
    )
    result = safe_frontend_redirect(None)

    assert result.startswith("https://fe.example.com/")
    assert result.endswith("/sso/callback")


# ==========================================
# 5b. Proteksi return path
# ==========================================
def test_safe_return_path_menerima_path_relatif():
    assert safe_return_path("/login") == "/login"
    assert safe_return_path("/register") == "/register"


def test_safe_return_path_menolak_path_luar():
    assert safe_return_path("//penyerang.example.com") == ""
    assert safe_return_path("https://penyerang.example.com") == ""
    assert safe_return_path("javascript:alert(1)") == ""
    assert safe_return_path(None) == ""


# ==========================================
# 6. Authorize URL
# ==========================================
def test_build_authorize_url_memuat_parameter_pkce():
    cfg = SsoConfig(
        enabled=True,
        client_id="cid",
        authorize_url="https://provider.example.com/authorize",
        redirect_uri="https://be.example.com/api/auth/sso/callback",
        scopes="openid email",
    )
    url = build_authorize_url(cfg, "STATE123", "CHALLENGE456")

    assert "response_type=code" in url
    assert "client_id=cid" in url
    assert "code_challenge=CHALLENGE456" in url
    assert "code_challenge_method=S256" in url
    assert "state=STATE123" in url
    assert "redirect_uri=" in url


# ==========================================
# 7. Masking secret
# ==========================================
def test_mask_secret():
    assert mask_secret("") == ""
    assert mask_secret("ab") == "**"
    assert mask_secret("abcdefgh").startswith("ab")
    assert "abcdefgh" not in mask_secret("abcdefgh")


# ==========================================
# 8. Konfigurasi: env + override file
# ==========================================
def test_override_file_menimpa_env(sso_config_file: Path, monkeypatch):
    monkeypatch.setattr(
        sso_mod.settings, "SSO_ENABLED", False, raising=False
    )
    monkeypatch.setattr(
        sso_mod.settings, "SSO_CLIENT_ID", "env-client", raising=False
    )

    save_sso_overrides({"enabled": True, "client_id": "file-client"})

    cfg = get_sso_config()
    assert cfg.enabled is True
    assert cfg.client_id == "file-client"


def test_override_tertulis_sebagai_json(sso_config_file: Path):
    save_sso_overrides({"client_id": "file-client"})
    data = json.loads(sso_config_file.read_text(encoding="utf-8"))

    assert data["client_id"] == "file-client"


def test_reset_mengembalikan_ke_env(sso_config_file: Path, monkeypatch):
    monkeypatch.setattr(
        sso_mod.settings, "SSO_CLIENT_ID", "env-client", raising=False
    )
    save_sso_overrides({"client_id": "file-client"})
    assert get_sso_config().client_id == "file-client"

    reset_sso_overrides()
    assert get_sso_config().client_id == "env-client"


def test_file_json_rusak_tidak_menggagalkan_aplikasi(sso_config_file: Path):
    sso_config_file.write_text("{bukan json", encoding="utf-8")

    cfg = get_sso_config()
    # Tidak melempar — konfigurasi fallback ke nilai env.
    assert cfg is not None


def test_is_ready_membutuhkan_field_lengkap():
    assert SsoConfig(enabled=True).is_ready is False
    assert (
        SsoConfig(
            enabled=True,
            client_id="cid",
            authorize_url="https://p/authorize",
            token_url="https://p/token",
            userinfo_url="https://p/userinfo",
            redirect_uri="https://be/cb",
        ).is_ready
        is True
    )


def test_allowed_frontend_origins_mengabaikan_wildcard(monkeypatch):
    monkeypatch.setattr(sso_mod.settings, "FRONTEND_URL", "https://fe.example.com", raising=False)
    monkeypatch.setattr(sso_mod.settings, "CORS_ORIGINS", "*", raising=False)

    origins = allowed_frontend_origins()
    assert "https://fe.example.com" in origins
    assert "*" not in origins
