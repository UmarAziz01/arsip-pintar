"""Pydantic schemas untuk endpoint /api/admin/*.

Semua schema di sini dipakai oleh ``admin/router.py``. Tidak depend
dengan modul lain — kalau ada perubahan, sesuaikan dengan types di
``frontend/src/api/endpoints/api.service.ts``.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


# ── Storage monitor ────────────────────────────────────────────────────
class StorageOverview(BaseModel):
    """Agregat total storage sistem.

    ``total_used_reported`` = SUM(users_arsip.penyimpanan_terpakai_byte)
    — angka kumulatif-inkremental (naik tiap upload, tidak turun saat
    soft-delete).

    ``total_used_live`` = SUM(dokumen.ukuran_byte WHERE is_deleted=false)
    — angka "live" yang merepresentasikan file benar-benar tersimpan.
    Drift antara dua angka biasanya = bytes dari dokumen yang sudah
    di-soft-delete tapi counter usage-nya belum di-recompute.
    """

    user_count: int
    total_used_reported: int
    total_used_live: int
    total_quota: int
    total_docs: int
    total_dihapus: int


class UserStorageRow(BaseModel):
    id: str
    nama: str
    email: str
    is_active: bool
    used_reported: int
    used_live: int
    quota: int
    pct: float
    doc_count: int
    api_key_count: int


class StatusDistribution(BaseModel):
    status: str
    count: int


# ── User management ────────────────────────────────────────────────────
class UserSummary(BaseModel):
    id: str
    nama: str
    email: str
    is_active: bool
    kuota_penyimpanan_byte: int
    penyimpanan_terpakai_byte: int
    created_at: datetime


class UserDetail(UserSummary):
    doc_count: int
    api_key_count: int
    last_upload_at: Optional[datetime] = None


class QuotaUpdateIn(BaseModel):
    """Patch body untuk set kuota baru. Cap 10 TB supaya typo tidak bikin
    storage dialokasikan tak terbatas."""

    kuota_penyimpanan_byte: int = Field(..., ge=0, le=10 * 1024**4)


# ── API key admin ──────────────────────────────────────────────────────
class ApiKeyAdminOut(BaseModel):
    id_api_key: int
    id_user: str
    user_email: str
    user_nama: str
    is_active: bool
    created_at: datetime
    last_used_at: Optional[datetime] = None


class ApiKeyBulkCreateIn(BaseModel):
    user_ids: List[str] = Field(..., min_length=1, max_length=100)


class ApiKeyBulkCreatedOut(BaseModel):
    user_id: str
    user_email: str
    id_api_key: int
    plain_key: str
    created_at: datetime


# ── Password reset ─────────────────────────────────────────────────────
class PasswordResetOut(BaseModel):
    user_id: str
    new_password: str


# ── Model files ────────────────────────────────────────────────────────
class ModelFileInfo(BaseModel):
    filename: str
    exists: bool
    size_bytes: int
    mtime: Optional[datetime] = None


class ModelStatusOut(BaseModel):
    files: List[ModelFileInfo]
    session_loaded: bool


# ── SSO / OIDC ─────────────────────────────────────────────────────────
class SsoConfigOut(BaseModel):
    """Konfigurasi SSO efektif + provenance tiap field."""

    enabled: bool
    ready: bool
    client_id: str
    client_secret_set: bool
    client_secret_masked: str
    authorize_url: str
    token_url: str
    userinfo_url: str
    redirect_uri: str
    scopes: str
    allowed_domains: List[str]
    button_label: str
    auto_register: bool
    # Field mana yang di-override oleh file JSON (bukan env).
    overridden_fields: List[str]
    # Lokasi file override di disk.
    config_file: str
    # Ada override file sama sekali?
    has_file_override: bool


class SsoConfigUpdateIn(BaseModel):
    """Partial update konfigurasi SSO.

    Field yang tidak dikirim (atau dikirim ``None``) tidak berubah. Untuk
    ``client_secret``, ``None`` berarti "jangan diubah" sedangkan string
    kosong berarti "hapus secret".
    """

    enabled: Optional[bool] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    authorize_url: Optional[str] = None
    token_url: Optional[str] = None
    userinfo_url: Optional[str] = None
    redirect_uri: Optional[str] = None
    scopes: Optional[str] = None
    allowed_domains: Optional[List[str]] = None
    button_label: Optional[str] = None
    auto_register: Optional[bool] = None


class GDriveConfigOut(BaseModel):
    """Konfigurasi Google Drive efektif + provenance tiap field."""

    enabled: bool
    ready: bool
    api_key_set: bool
    api_key_masked: str
    client_id: str
    client_secret_set: bool
    client_secret_masked: str
    redirect_uri: str
    scopes: str
    root_folder: str
    mirror_enabled: bool
    # Field mana yang di-override oleh file JSON (bukan env).
    overridden_fields: List[str]
    # Lokasi file override di disk.
    config_file: str
    # Ada override file sama sekali?
    has_file_override: bool


class GDriveConfigUpdateIn(BaseModel):
    """Partial update konfigurasi Google Drive.

    Field yang tidak dikirim (atau dikirim ``None``) tidak berubah. Untuk
    ``client_secret``, ``None`` berarti "jangan diubah" sedangkan string
    kosong berarti "hapus secret".
    """

    enabled: Optional[bool] = None
    api_key: Optional[str] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    redirect_uri: Optional[str] = None
    scopes: Optional[str] = None
    root_folder: Optional[str] = None
    mirror_enabled: Optional[bool] = None
