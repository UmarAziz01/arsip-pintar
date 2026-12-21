"""Konfigurasi runtime Google Drive (env + override file JSON).

Pola sama dengan ``app/core/sso.py``:

1. **Environment variable** — baseline (lihat ``app/core/config.py``).
2. **Override file JSON di disk** (``settings.GOOGLE_DRIVE_CONFIG_FILE``) —
   layer yang dikelola admin lewat UI ``/admin/gdrive/config``.
   Efektif: env << file.

Bedanya dengan SSO: ``client_secret`` disimpan **terenkripsi** (Fernet, kunci
dari ``JWT_SECRET_KEY``) di file override, jadi file di disk tidak menyimpan
secret dalam bentuk plaintext.

Tanpa perubahan skema DB: kredensial OAuth bersifat per-deployment, bukan
per-user. Tiap user tetap mengotorisasi dengan akun Google-nya sendiri.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field

from app.core.config import settings

logger = logging.getLogger(__name__)

# Kunci yang boleh di-override admin lewat file JSON.
OVERRIDE_KEYS = frozenset(
    {
        "enabled",
        "api_key",
        "client_id",
        "client_secret",
        "redirect_uri",
        "scopes",
        "root_folder",
        "mirror_enabled",
    }
)


class GDriveConfig(BaseModel):
    """Konfigurasi Google Drive efektif (env + override file digabung)."""

    enabled: bool = False
    api_key: str = ""
    client_id: str = ""
    client_secret: str = ""
    redirect_uri: str = ""
    scopes: str = "https://www.googleapis.com/auth/drive.file"
    root_folder: str = "Arsip Pintar"
    mirror_enabled: bool = True

    @property
    def is_ready(self) -> bool:
        """True kalau OAuth siap dipakai (client id + secret + redirect URI)."""
        return bool(self.enabled and self.client_id and self.client_secret and self.redirect_uri)

    @property
    def api_key_present(self) -> bool:
        return bool(self.api_key.strip())


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.JWT_SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def encrypt(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt(cipher: str) -> str:
    if not cipher:
        return ""
    try:
        return _fernet().decrypt(cipher.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        logger.warning("Secret Google Drive di file override tidak bisa didekripsi — diabaikan.")
        return ""


def config_path() -> Path:
    return Path(settings.GOOGLE_DRIVE_CONFIG_FILE)


def _env_config() -> GDriveConfig:
    return GDriveConfig(
        enabled=settings.GOOGLE_DRIVE_ENABLED,
        api_key=settings.GOOGLE_API_KEY.strip(),
        client_id=settings.GOOGLE_CLIENT_ID.strip(),
        client_secret=settings.GOOGLE_CLIENT_SECRET.strip(),
        redirect_uri=settings.GOOGLE_REDIRECT_URI.strip(),
        scopes=settings.GOOGLE_SCOPES.strip(),
        root_folder=settings.GOOGLE_DRIVE_ROOT_FOLDER.strip() or "Arsip Pintar",
        mirror_enabled=settings.GOOGLE_DRIVE_MIRROR_ENABLED,
    )


def read_overrides() -> dict[str, Any]:
    path = config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError, OSError):
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("File konfigurasi Google Drive %s bukan JSON valid — diabaikan.", path)
        return {}
    if not isinstance(data, dict):
        logger.warning("File konfigurasi Google Drive %s harus berisi object — diabaikan.", path)
        return {}

    clean: dict[str, Any] = {}
    for key in OVERRIDE_KEYS:
        if key not in data:
            continue
        value = data[key]
        if key == "client_secret":
            value = decrypt(str(value or ""))
        clean[key] = value
    return clean


_config_cache: tuple[Optional[float], str, GDriveConfig] | None = None


def get_gdrive_config() -> GDriveConfig:
    """Konfigurasi efektif. Cache di-invalidasi otomatis saat file berubah.

    Nilai env ikut jadi bagian kunci cache — jadi perubahan env (mis. saat
    testing atau reload) langsung terlihat tanpa harus restart.
    """
    global _config_cache

    path = config_path()
    try:
        mtime: Optional[float] = path.stat().st_mtime
    except OSError:
        mtime = None

    base = _env_config()
    env_signature = base.model_dump_json()

    if _config_cache is not None and _config_cache[0] == mtime and _config_cache[1] == env_signature:
        return _config_cache[2]

    overrides = read_overrides()
    merged = base.model_copy()
    if overrides:
        try:
            merged = GDriveConfig(**{**base.model_dump(), **overrides})
        except Exception:
            logger.exception("Override konfigurasi Google Drive tidak valid — memakai nilai env.")
            merged = base

    _config_cache = (mtime, env_signature, merged)
    return merged


def save_gdrive_overrides(patch: dict[str, Any]) -> GDriveConfig:
    """Simpan override admin ke file JSON dan kembalikan konfigurasi efektif."""
    clean = {k: v for k, v in patch.items() if k in OVERRIDE_KEYS}
    stored: dict[str, Any] = {}
    for key, value in clean.items():
        stored[key] = encrypt(str(value)) if key == "client_secret" else value

    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(stored, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return get_gdrive_config()


def reset_gdrive_overrides() -> GDriveConfig:
    """Hapus file override — konfigurasi kembali ke nilai env."""
    path = config_path()
    try:
        path.unlink()
    except (FileNotFoundError, OSError):
        pass
    return get_gdrive_config()


def mask_secret(value: str) -> str:
    """Samarkan secret untuk ditampilkan di UI admin."""
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * 6}({len(value)} karakter)"


__all__ = [
    "GDriveConfig",
    "config_path",
    "get_gdrive_config",
    "mask_secret",
    "read_overrides",
    "reset_gdrive_overrides",
    "save_gdrive_overrides",
]
