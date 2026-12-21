"""Test integrasi alur SSO (OIDC) di level router.

Mensimulasikan browser: GET /auth/sso/start → provider (dimock) →
GET /auth/sso/callback → FE dapat kode → POST /auth/sso/exchange.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, unquote, urlsplit
import uuid

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.common.dependencies import get_db
from app.core import sso as sso_mod
from app.core.security import decode_access_token
from app.modules.sso.router import router

FE_ORIGIN = "https://fe.example.com"
BE_ORIGIN = "https://be.example.com"

SSO_EMAIL = "mahasiswa@kampus.ac.id"


def _extract_state(location: str) -> str:
    """Ambil parameter ``state`` dari URL authorize.

    State berisi base64 yang bisa di-pad dengan ``=``, jadi harus
    di-parse sebagai query string (bukan split manual).
    """
    return parse_qs(urlsplit(location).query)["state"][0]


@pytest.fixture
def db_state():
    """State DB tiruan — ``user`` yang dikembalikan saat lookup email.

    Set ke ``None`` untuk mensimulasikan email yang belum punya akun lokal.
    """
    return {
        "user": SimpleNamespace(
            id=uuid.UUID("11111111-2222-3333-4444-555555555555"),
            email=SSO_EMAIL,
            nama="Mahasiswa SSO",
            is_active=True,
        )
    }


@pytest.fixture
def mock_db(db_state):
    """DB tiruan — user yang dikembalikan mengikuti ``db_state``."""
    db = AsyncMock()
    db.commit = AsyncMock()
    db.flush = AsyncMock()

    result = SimpleNamespace(scalar_one_or_none=lambda: db_state["user"])
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.fixture
def sso_env(monkeypatch, tmp_path):
    """Konfigurasi SSO aktif menunjuk ke URL provider palsu."""
    monkeypatch.setattr(sso_mod.settings, "SSO_CONFIG_FILE", str(tmp_path / "sso.json"))
    monkeypatch.setattr(sso_mod.settings, "FRONTEND_URL", FE_ORIGIN)
    monkeypatch.setattr(sso_mod.settings, "CORS_ORIGINS", FE_ORIGIN)
    monkeypatch.setattr(sso_mod, "_config_cache", None)

    monkeypatch.setattr(sso_mod.settings, "SSO_ENABLED", True, raising=False)
    monkeypatch.setattr(sso_mod.settings, "SSO_CLIENT_ID", "test-client", raising=False)
    monkeypatch.setattr(sso_mod.settings, "SSO_CLIENT_SECRET", "test-secret", raising=False)
    monkeypatch.setattr(
        sso_mod.settings,
        "SSO_AUTHORIZE_URL",
        "https://provider.example.com/authorize",
        raising=False,
    )
    monkeypatch.setattr(
        sso_mod.settings, "SSO_TOKEN_URL", "https://provider.example.com/token", raising=False
    )
    monkeypatch.setattr(
        sso_mod.settings,
        "SSO_USERINFO_URL",
        "https://provider.example.com/userinfo",
        raising=False,
    )
    monkeypatch.setattr(
        sso_mod.settings,
        "SSO_REDIRECT_URI",
        f"{BE_ORIGIN}/api/auth/sso/callback",
        raising=False,
    )
    monkeypatch.setattr(sso_mod.settings, "SSO_ALLOWED_DOMAINS", [], raising=False)
    yield
    monkeypatch.setattr(sso_mod, "_config_cache", None)


@pytest_asyncio.fixture
async def client(mock_db):
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: mock_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BE_ORIGIN) as ac:
        yield ac


@pytest.fixture
def mock_provider(monkeypatch):
    """Stub httpx.AsyncClient supaya token & userinfo provider palsu."""

    class FakeResponse:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code
            self.text = str(payload)

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, headers=None):
            assert url == "https://provider.example.com/token"
            assert data["code"] == "auth-code-123"
            assert data["grant_type"] == "authorization_code"
            assert data["code_verifier"]
            return FakeResponse({"access_token": "provider-access-token"})

        async def get(self, url, headers=None):
            assert url == "https://provider.example.com/userinfo"
            assert headers["Authorization"] == "Bearer provider-access-token"
            return FakeResponse(
                {
                    "email": "Mahasiswa@Kampus.ac.id",
                    "name": "Mahasiswa SSO",
                    "sub": "provider-subject-1",
                    "email_verified": True,
                }
            )

    monkeypatch.setattr(sso_mod.httpx, "AsyncClient", FakeAsyncClient)


# ==========================================
# 1. Status publik
# ==========================================
@pytest.mark.asyncio
async def test_status_menampilkan_sso_ready(client, sso_env):
    resp = await client.get("/api/auth/sso/status")

    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True
    assert body["ready"] is True
    assert body["button_label"]
    assert body["provider_hint"] == "provider.example.com"


# ==========================================
# 2. Start → redirect ke provider
# ==========================================
@pytest.mark.asyncio
async def test_start_redirect_ke_provider_dengan_pkce(client, sso_env):
    resp = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )

    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith("https://provider.example.com/authorize?")
    assert "response_type=code" in location
    assert "code_challenge_method=S256" in location
    assert "state=" in location

    # Cookie state harus dibuat (path callback backend).
    assert "arsip_sso_state" in resp.cookies


@pytest.mark.asyncio
async def test_start_menolak_redirect_uri_origin_asing(client, sso_env):
    resp = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": "https://penyerang.example.com/steal"}
    )

    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_start_503_kalau_belum_dikonfigurasi(client, sso_env, monkeypatch):
    monkeypatch.setattr(sso_mod.settings, "SSO_ENABLED", False, raising=False)
    monkeypatch.setattr(sso_mod, "_config_cache", None)

    resp = await client.get("/api/auth/sso/start")
    assert resp.status_code == 503


# ==========================================
# 3. Callback → handoff → exchange
# ==========================================
@pytest.mark.asyncio
async def test_alur_lengkap_start_callback_exchange(client, sso_env, mock_provider, mock_db):
    # 1) Start — ambil state + cookie.
    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])

    # 2) Callback dari provider.
    cb = await client.get(
        "/api/auth/sso/callback",
        params={"code": "auth-code-123", "state": state},
        cookies={"arsip_sso_state": start.cookies.get("arsip_sso_state") or ""},
    )
    assert cb.status_code == 302
    assert cb.headers["location"].startswith(f"{FE_ORIGIN}/sso/callback?code=")

    handoff_code = cb.headers["location"].split("code=")[1]

    # 3) FE menukar kode jadi token.
    ex = await client.post("/api/auth/sso/exchange", json={"code": handoff_code})
    assert ex.status_code == 200
    body = ex.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["email"] == "mahasiswa@kampus.ac.id"

    payload = decode_access_token(body["access_token"])
    assert payload["email"] == "mahasiswa@kampus.ac.id"
    assert payload["type"] == "access"


@pytest.mark.asyncio
async def test_kode_handoff_hanya_bisa_dipakai_satu_kali(
    client, sso_env, mock_provider, mock_db
):
    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])
    cb = await client.get(
        "/api/auth/sso/callback",
        params={"code": "auth-code-123", "state": state},
        cookies={"arsip_sso_state": start.cookies.get("arsip_sso_state") or ""},
    )
    handoff_code = cb.headers["location"].split("code=")[1]

    assert (await client.post("/api/auth/sso/exchange", json={"code": handoff_code})).status_code == 200
    assert (
        await client.post("/api/auth/sso/exchange", json={"code": handoff_code})
    ).status_code == 400


@pytest.mark.asyncio
async def test_callback_ditolak_tanpa_cookie_state(client, sso_env, mock_provider):
    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])

    # Cookie sengaja tidak dikirim — cookie jar dikosongkan dulu supaya
    # callback benar-benar tanpa cookie state.
    client.cookies.clear()
    resp = await client.get("/api/auth/sso/callback", params={"code": "x", "state": state})
    # Error dikembalikan ke halaman login FE, bukan JSON mentah.
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(f"{FE_ORIGIN}/login?sso_error=")


@pytest.mark.asyncio
async def test_callback_ditolak_kalau_state_palsu(client, sso_env, mock_provider):
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "x", "state": "state-palsu"},
        cookies={"arsip_sso_state": "nonce"},
    )
    # State tidak bisa dibaca → tujuan redirect jatuh ke FRONTEND_URL.
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(f"{FE_ORIGIN}/login?sso_error=")


@pytest.mark.asyncio
async def test_callback_ditolak_kalau_provider_menolak(
    client, sso_env, mock_provider, monkeypatch
):
    class FakeResponse:
        status_code = 400
        text = "invalid_grant"

        def json(self):
            return {}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(sso_mod.httpx, "AsyncClient", FakeAsyncClient)

    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "bad", "state": state},
        cookies={"arsip_sso_state": start.cookies.get("arsip_sso_state") or ""},
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(f"{FE_ORIGIN}/login?sso_error=")


@pytest.mark.asyncio
async def test_callback_403_kalau_domain_tidak_diizinkan(
    client, sso_env, mock_provider, monkeypatch
):
    monkeypatch.setattr(sso_mod.settings, "SSO_ALLOWED_DOMAINS", ["uin.ac.id"], raising=False)
    monkeypatch.setattr(sso_mod, "_config_cache", None)

    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "auth-code-123", "state": state},
        cookies={"arsip_sso_state": start.cookies.get("arsip_sso_state") or ""},
    )
    assert resp.status_code == 302
    assert "sso_error=" in resp.headers["location"]
    assert "diizinkan" in resp.headers["location"]


@pytest.mark.asyncio
async def test_callback_403_kalau_auto_register_mati_dan_user_baru(
    client, sso_env, mock_provider, db_state, monkeypatch
):
    monkeypatch.setattr(sso_mod.settings, "SSO_AUTO_REGISTER", False, raising=False)
    monkeypatch.setattr(sso_mod, "_config_cache", None)
    db_state["user"] = None  # email ini belum punya akun lokal

    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "auth-code-123", "state": state},
        cookies={"arsip_sso_state": start.cookies.get("arsip_sso_state") or ""},
    )
    assert resp.status_code == 302
    assert "belum terdaftar" in unquote(resp.headers["location"])


@pytest.mark.asyncio
async def test_callback_oke_kalau_auto_register_mati_tapi_user_sudah_ada(
    client, sso_env, mock_provider, monkeypatch
):
    """User yang sudah punya akun lokal tetap boleh login walau auto-register mati."""
    monkeypatch.setattr(sso_mod.settings, "SSO_AUTO_REGISTER", False, raising=False)
    monkeypatch.setattr(sso_mod, "_config_cache", None)

    start = await client.get(
        "/api/auth/sso/start", params={"redirect_uri": f"{FE_ORIGIN}/sso/callback"}
    )
    state = _extract_state(start.headers["location"])
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "auth-code-123", "state": state},
        cookies={"arsip_sso_state": start.cookies.get("arsip_sso_state") or ""},
    )
    assert resp.status_code == 302


@pytest.mark.asyncio
async def test_callback_error_kembali_ke_halaman_asal(client, sso_env, mock_provider):
    """Error dari alur yang dimulai di /register kembali ke /register."""
    start = await client.get(
        "/api/auth/sso/start",
        params={
            "redirect_uri": f"{FE_ORIGIN}/sso/callback",
            "return_path": "/register",
        },
    )
    state = _extract_state(start.headers["location"])
    # Cookie state tidak dikirim → alur gagal dan dikembalikan ke /register.
    client.cookies.clear()
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "auth-code-123", "state": state},
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(f"{FE_ORIGIN}/register?sso_error=")


@pytest.mark.asyncio
async def test_return_path_asing_ditolak(client, sso_env, mock_provider):
    """Return path ke domain lain tidak dipakai sebagai tujuan redirect."""
    start = await client.get(
        "/api/auth/sso/start",
        params={
            "redirect_uri": f"{FE_ORIGIN}/sso/callback",
            "return_path": "//penyerang.example.com",
        },
    )
    state = _extract_state(start.headers["location"])
    client.cookies.clear()
    resp = await client.get(
        "/api/auth/sso/callback",
        params={"code": "x", "state": state},
    )
    assert resp.status_code == 302
    assert resp.headers["location"].startswith(f"{FE_ORIGIN}/login?sso_error=")


@pytest.mark.asyncio
async def test_exchange_400_kalau_kode_ngawur(client, sso_env):
    resp = await client.post("/api/auth/sso/exchange", json={"code": "kode-ngawur-12345"})
    assert resp.status_code == 400
