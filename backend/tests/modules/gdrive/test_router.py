"""Test alur koneksi Google Drive per-user di level router.

Mensimulasikan browser: tiket connect → redirect ke consent Google →
callback → token tersimpan di DB → halaman pengaturan FE.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.common.dependencies import CurrentUser, get_current_user, get_db
from app.core import gdrive as gdrive_mod
from app.modules.gdrive import router as gdrive_router_mod
from app.modules.gdrive.router import router

FE_ORIGIN = "https://fe.example.com"
BE_ORIGIN = "https://be.example.com"
USER_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")


@pytest.fixture(autouse=True)
def override_file(tmp_path, monkeypatch):
    """Override file diarahkan ke tmp — file konfigurasi asli tidak tersentuh."""
    path = tmp_path / "gdrive_config.json"
    monkeypatch.setattr(
        gdrive_mod.settings, "GOOGLE_DRIVE_CONFIG_FILE", str(path), raising=False
    )
    return path


@pytest.fixture
def gdrive_env(monkeypatch):
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_DRIVE_ENABLED", True, raising=False)
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_ID", "client-123", raising=False)
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_SECRET", "secret-123", raising=False)
    monkeypatch.setattr(
        gdrive_mod.settings,
        "GOOGLE_REDIRECT_URI",
        f"{BE_ORIGIN}/api/auth/google/callback",
        raising=False,
    )
    monkeypatch.setattr(gdrive_mod.settings, "FRONTEND_URL", FE_ORIGIN, raising=False)
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_DRIVE_ROOT_FOLDER", "Arsip Pintar")
    yield


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.commit = AsyncMock()
    db.flush = AsyncMock()
    db.delete = AsyncMock()
    db.refresh = AsyncMock()
    return db


@pytest.fixture
def current_user():
    return CurrentUser(user_id=str(USER_ID), email="mhs@kampus.ac.id", auth_method="jwt")


@pytest_asyncio.fixture
async def client(mock_db, current_user):
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_current_user] = lambda: current_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BE_ORIGIN) as ac:
        yield ac


# ==========================================
# 1. Status
# ==========================================
@pytest.mark.asyncio
async def test_status_belum_terhubung(client, gdrive_env, monkeypatch):
    monkeypatch.setattr(gdrive_router_mod.service, "get_token", AsyncMock(return_value=None))
    monkeypatch.setattr(gdrive_router_mod.service, "count_synced", AsyncMock(return_value=(0, None)))

    resp = await client.get("/api/auth/google/status")

    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True
    assert body["configured"] is True
    assert body["connected"] is False
    assert body["root_folder"] == "Arsip Pintar"
    assert body["folder_labels"] == ["KRS", "KHS", "Transkrip", "Sertifikat"]


@pytest.mark.asyncio
async def test_status_terhubung(client, gdrive_env, monkeypatch):
    record = SimpleNamespace(google_email="mhs@kampus.ac.id")
    monkeypatch.setattr(gdrive_router_mod.service, "get_token", AsyncMock(return_value=record))
    monkeypatch.setattr(gdrive_router_mod.service, "count_synced", AsyncMock(return_value=(3, None)))

    body = (await client.get("/api/auth/google/status")).json()

    assert body["connected"] is True
    assert body["google_email"] == "mhs@kampus.ac.id"
    assert body["synced_count"] == 3


# ==========================================
# 2. Tiket + connect
# ==========================================
@pytest.mark.asyncio
async def test_connect_ticket_dan_redirect_ke_google(client, gdrive_env):
    ticket_resp = await client.post("/api/auth/google/connect-ticket")
    assert ticket_resp.status_code == 200
    ticket = ticket_resp.json()["ticket"]
    assert ticket

    resp = await client.get("/api/auth/google/connect", params={"ticket": ticket})

    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert parse_qs(urlsplit(location).query)["client_id"] == ["client-123"]
    # Cookie state dibuat supaya callback bisa diverifikasi.
    assert "arsip_gdrive_state" in resp.cookies


@pytest.mark.asyncio
async def test_ticket_hanya_bisa_dipakai_satu_kali(client, gdrive_env):
    ticket = (await client.post("/api/auth/google/connect-ticket")).json()["ticket"]

    first = await client.get("/api/auth/google/connect", params={"ticket": ticket})
    second = await client.get("/api/auth/google/connect", params={"ticket": ticket})

    assert first.status_code == 302
    assert second.status_code == 400


@pytest.mark.asyncio
async def test_connect_503_kalau_belum_dikonfigurasi(client, gdrive_env, monkeypatch):
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_DRIVE_ENABLED", False, raising=False)

    resp = await client.post("/api/auth/google/connect-ticket")
    assert resp.status_code == 503


# ==========================================
# 3. Callback
# ==========================================
@pytest.mark.asyncio
async def test_callback_simpan_token_dan_kembali_ke_fe(client, gdrive_env, monkeypatch):
    ticket = (await client.post("/api/auth/google/connect-ticket")).json()["ticket"]
    start = await client.get("/api/auth/google/connect", params={"ticket": ticket})
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]

    async def fake_exchange(code):
        assert code == "google-code-123"
        return {"access_token": "at", "refresh_token": "rt", "expires_in": 3600}

    monkeypatch.setattr(gdrive_mod, "exchange_code", fake_exchange)
    monkeypatch.setattr(
        gdrive_router_mod.service,
        "store_token",
        AsyncMock(return_value=SimpleNamespace(google_email="mhs@kampus.ac.id")),
    )

    resp = await client.get(
        "/api/auth/google/callback",
        params={"code": "google-code-123", "state": state},
        cookies={"arsip_gdrive_state": start.cookies.get("arsip_gdrive_state") or ""},
    )

    assert resp.status_code == 302
    assert resp.headers["location"].startswith(f"{FE_ORIGIN}/settings?google=")
    assert "mhs@kampus.ac.id" in unquote(resp.headers["location"])


@pytest.mark.asyncio
async def test_callback_ditolak_tanpa_cookie_state(client, gdrive_env, monkeypatch):
    ticket = (await client.post("/api/auth/google/connect-ticket")).json()["ticket"]
    start = await client.get("/api/auth/google/connect", params={"ticket": ticket})
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]

    client.cookies.clear()
    resp = await client.get(
        "/api/auth/google/callback", params={"code": "x", "state": state}
    )

    assert resp.status_code == 302
    assert "google_error=" in resp.headers["location"]


@pytest.mark.asyncio
async def test_callback_ditolak_kalau_google_menolak(client, gdrive_env):
    resp = await client.get("/api/auth/google/callback", params={"error": "access_denied"})
    assert resp.status_code == 302
    assert "google_error=" in resp.headers["location"]


# ==========================================
# 4. Disconnect & sync
# ==========================================


@pytest.mark.asyncio
async def test_disconnect(client, gdrive_env, monkeypatch):
    disconnect = AsyncMock()
    monkeypatch.setattr(gdrive_router_mod.service, "disconnect", disconnect)

    resp = await client.delete("/api/auth/google/disconnect")

    assert resp.status_code == 200
    disconnect.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_menjalankan_sinkronisasi(client, gdrive_env, monkeypatch):
    sync = AsyncMock(
        return_value={"total": 3, "synced": 2, "failed": 0, "skipped": 1, "message": "selesai"}
    )
    monkeypatch.setattr(gdrive_router_mod.service, "sync_all_documents", sync)

    resp = await client.post("/api/auth/google/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert body["synced"] == 2


# ==========================================
# 5. Endpoint authorize + API key
# ==========================================
@pytest.mark.asyncio
async def test_authorize_memberi_url_consent(client, gdrive_env, monkeypatch):
    monkeypatch.setattr(
        gdrive_router_mod, "_api_key_status", AsyncMock(return_value={"valid": True, "drive_api_enabled": True})
    )

    resp = await client.get("/api/auth/google/authorize")

    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True
    assert body["authorize_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert body["client_id"] == "client-123"
    assert body["redirect_uri"] == f"{BE_ORIGIN}/api/auth/google/callback"


@pytest.mark.asyncio
async def test_authorize_tanpa_client_id_tetap_200_dengan_panduan(client, gdrive_env, monkeypatch):
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_ID", "", raising=False)
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_SECRET", "", raising=False)
    monkeypatch.setattr(
        gdrive_router_mod,
        "_api_key_status",
        AsyncMock(return_value={"valid": True, "drive_api_enabled": True}),
    )

    resp = await client.get("/api/auth/google/authorize")

    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False
    assert body["authorize_url"] is None
    assert "OAuth" in body["message"]


@pytest.mark.asyncio
async def test_status_melaporkan_api_key(client, gdrive_env, monkeypatch):
    monkeypatch.setattr(
        gdrive_router_mod,
        "_api_key_status",
        AsyncMock(return_value={"valid": True, "drive_api_enabled": True, "message": "ok"}),
    )
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_API_KEY", "AIza-test", raising=False)
    monkeypatch.setattr(gdrive_router_mod.service, "get_token", AsyncMock(return_value=None))

    body = (await client.get("/api/auth/google/status")).json()

    assert body["api_key_present"] is True
    assert body["api_key_valid"] is True
    assert body["drive_api_enabled"] is True
