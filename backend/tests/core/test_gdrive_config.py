"""Test konfigurasi runtime Google Drive (env + override file JSON).

Override file ditulis ke tmp_path supaya file asli tidak tersentuh.
"""

from __future__ import annotations

import json

import pytest

from app.core import gdrive_config as mod


@pytest.fixture(autouse=True)
def config_file(tmp_path, monkeypatch):
    """Arahkan override file ke tmp — file asli tidak boleh tersentuh."""
    path = tmp_path / "gdrive_config.json"
    monkeypatch.setattr(mod.settings, "GOOGLE_DRIVE_CONFIG_FILE", str(path), raising=False)
    return path


@pytest.fixture
def env_base(monkeypatch):
    monkeypatch.setattr(mod.settings, "GOOGLE_DRIVE_ENABLED", False, raising=False)
    monkeypatch.setattr(mod.settings, "GOOGLE_API_KEY", "", raising=False)
    monkeypatch.setattr(mod.settings, "GOOGLE_CLIENT_ID", "", raising=False)
    monkeypatch.setattr(mod.settings, "GOOGLE_CLIENT_SECRET", "", raising=False)
    monkeypatch.setattr(mod.settings, "GOOGLE_REDIRECT_URI", "", raising=False)
    monkeypatch.setattr(mod.settings, "GOOGLE_DRIVE_ROOT_FOLDER", "Arsip Pintar")
    monkeypatch.setattr(mod.settings, "GOOGLE_DRIVE_MIRROR_ENABLED", True)


def test_konfigurasi_dari_env_saja(env_base):
    cfg = mod.get_gdrive_config()

    assert cfg.enabled is False
    assert cfg.client_id == ""
    assert cfg.is_ready is False


def test_override_menimpa_env_dan_disimpan_terenkripsi(config_file, env_base):
    mod.save_gdrive_overrides(
        {
            "enabled": True,
            "client_id": "abc.apps.googleusercontent.com",
            "client_secret": "rahasia-super",
            "redirect_uri": "https://arsippintar.sinflab.my.id/api/auth/google/callback",
        }
    )

    raw = json.loads(config_file.read_text(encoding="utf-8"))
    # Secret tidak disimpan plaintext di disk.
    assert raw["client_secret"] != "rahasia-super"

    cfg = mod.get_gdrive_config()
    assert cfg.enabled is True
    assert cfg.client_id == "abc.apps.googleusercontent.com"
    assert cfg.client_secret == "rahasia-super"
    assert cfg.is_ready is True


def test_reset_hapus_override_kembali_ke_env(config_file, env_base):
    mod.save_gdrive_overrides({"client_id": "abc", "client_secret": "x"})
    assert mod.get_gdrive_config().client_id == "abc"

    mod.reset_gdrive_overrides()

    assert mod.get_gdrive_config().client_id == ""
    assert not config_file.exists()


def test_override_menang_atas_env(config_file, env_base, monkeypatch):
    """File override selalu menang atas env (env << file)."""
    mod.save_gdrive_overrides({"client_id": "abc"})
    assert mod.get_gdrive_config().client_id == "abc"

    monkeypatch.setattr(mod.settings, "GOOGLE_CLIENT_ID", "dari-env", raising=False)

    assert mod.get_gdrive_config().client_id == "abc"


def test_env_berubah_langsung_terlihat(config_file, env_base, monkeypatch):
    """Tanpa override, perubahan env langsung terlihat (tanpa restart)."""
    assert mod.get_gdrive_config().client_id == ""

    monkeypatch.setattr(mod.settings, "GOOGLE_CLIENT_ID", "dari-env", raising=False)

    assert mod.get_gdrive_config().client_id == "dari-env"


def test_mask_secret_menutup_nilai(config_file, env_base):
    assert mod.mask_secret("") == ""
    assert mod.mask_secret("abc") == "***"
    masked = mod.mask_secret("12345678")
    assert masked.startswith("12")
    assert "8 karakter" in masked
