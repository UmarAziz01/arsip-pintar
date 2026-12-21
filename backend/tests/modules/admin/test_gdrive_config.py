"""Test endpoint admin konfigurasi Google Drive (/api/admin/gdrive/config)."""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.common.dependencies import CurrentUser, get_current_user, require_admin
from app.core import gdrive_config as gdrive_config_mod
from app.modules.admin.router import router

ADMIN_EMAIL = "admin@kampus.ac.id"
USER_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")


@pytest.fixture(autouse=True)
def override_file(tmp_path, monkeypatch):
    """Override file diarahkan ke tmp — file konfigurasi asli tidak tersentuh."""
    path = tmp_path / "gdrive_config.json"
    monkeypatch.setattr(
        gdrive_config_mod.settings, "GOOGLE_DRIVE_CONFIG_FILE", str(path), raising=False
    )
    return path


@pytest.fixture(autouse=True)
def env_base(monkeypatch):
    monkeypatch.setattr(gdrive_config_mod.settings, "GOOGLE_DRIVE_ENABLED", False, raising=False)
    monkeypatch.setattr(gdrive_config_mod.settings, "GOOGLE_API_KEY", "", raising=False)
    monkeypatch.setattr(gdrive_config_mod.settings, "GOOGLE_CLIENT_ID", "", raising=False)
    monkeypatch.setattr(gdrive_config_mod.settings, "GOOGLE_CLIENT_SECRET", "", raising=False)
    monkeypatch.setattr(gdrive_config_mod.settings, "GOOGLE_REDIRECT_URI", "", raising=False)


@pytest_asyncio.fixture
async def client():
    app = FastAPI()
    app.include_router(router)
    admin = CurrentUser(user_id=str(USER_ID), email=ADMIN_EMAIL, auth_method="jwt")
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://be.example.com") as ac:
        yield ac


@pytest.mark.asyncio
async def test_get_menampilkan_konfigurasi_efektif(client):
    resp = await client.get("/api/admin/gdrive/config")

    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is False
    assert body["ready"] is False
    assert body["client_secret_set"] is False
    assert body["has_file_override"] is False
    assert body["config_file"].endswith("gdrive_config.json")


@pytest.mark.asyncio
async def test_patch_menyimpan_override_dan_menyeret_secret(client):
    resp = await client.patch(
        "/api/admin/gdrive/config",
        json={
            "enabled": True,
            "client_id": "abc.apps.googleusercontent.com",
            "client_secret": "rahasia",
            "redirect_uri": "https://arsippintar.sinflab.my.id/api/auth/google/callback",
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ready"] is True
    assert body["client_id"] == "abc.apps.googleusercontent.com"
    # Secret tidak pernah dikembalikan apa adanya.
    assert "rahasia" not in resp.text
    assert body["client_secret_set"] is True
    assert body["client_secret_masked"].startswith("ra")
    assert body["has_file_override"] is True
    assert "client_secret" in body["overridden_fields"]


@pytest.mark.asyncio
async def test_patch_tidak_mengubah_field_yang_tidak_dikirim(client):
    await client.patch("/api/admin/gdrive/config", json={"client_id": "abc"})

    resp = await client.patch("/api/admin/gdrive/config", json={"root_folder": "Arsip"})

    body = resp.json()
    assert body["client_id"] == "abc"
    assert body["root_folder"] == "Arsip"


@pytest.mark.asyncio
async def test_delete_menghapus_override(client):
    await client.patch("/api/admin/gdrive/config", json={"client_id": "abc"})

    resp = await client.delete("/api/admin/gdrive/config")

    assert resp.status_code == 200
    body = resp.json()
    assert body["client_id"] == ""
    assert body["has_file_override"] is False
