"""Skema payload endpoint Google Drive."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class GoogleDriveStatusOut(BaseModel):
    """Status koneksi Google Drive milik user yang sedang login."""

    enabled: bool = Field(description="Fitur Google Drive aktif di server?")
    configured: bool = Field(description="Client id/secret/redirect URI sudah lengkap?")
    connected: bool = Field(description="User sudah connect akun Google-nya?")
    google_email: Optional[str] = None
    root_folder: Optional[str] = None
    folder_labels: List[str] = Field(default_factory=list)
    synced_count: int = 0
    last_synced_at: Optional[str] = None
    api_key_present: bool = Field(
        default=False, description="API key project Google Cloud sudah diisi?"
    )
    api_key_valid: Optional[bool] = Field(
        default=None, description="API key diterima Google (dicek saat status diambil)?"
    )
    drive_api_enabled: Optional[bool] = Field(
        default=None, description="Google Drive API aktif di project API key?"
    )
    api_key_message: Optional[str] = None


class GoogleAuthorizeOut(BaseModel):
    """URL consent Google +Petunjuk setup."""

    configured: bool = Field(description="Client id/secret/redirect URI sudah lengkap?")
    authorize_url: Optional[str] = Field(
        default=None, description="URL consent Google (buka di browser untuk login)"
    )
    client_id: Optional[str] = None
    redirect_uri: Optional[str] = None
    scopes: Optional[str] = None
    api_key_valid: Optional[bool] = None
    drive_api_enabled: Optional[bool] = None
    message: str = ""


class GoogleConnectTicketOut(BaseModel):
    """Tiket sekali-pakai untuk memulai alur OAuth (top-level navigation)."""

    ticket: str
    authorize_url_hint: str = "https://accounts.google.com/o/oauth2/v2/auth"


class GoogleSyncResultOut(BaseModel):
    """Hasil sinkronisasi dokumen ke Google Drive."""

    total: int = 0
    synced: int = 0
    failed: int = 0
    skipped: int = 0
    message: str = ""
