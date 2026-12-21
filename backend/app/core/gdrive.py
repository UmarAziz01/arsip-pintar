"""Klien Google Drive REST API + OAuth2.

Semua fungsi di sini stateless — tidak menyentuh database. Modul
``app/modules/gdrive/service.py`` yang menyimpan token dan memanggil
fungsi-fungsi ini.

Catatan penting soal "API key":
    Google Drive API **tidak bisa** menulis file memakai API key. API key
    hanya untuk akses data publik / read-only. Menulis ke Drive user
    memerlukan OAuth 2.0 (Authorization Code) sehingga file benar-benar
    masuk ke Drive milik user tersebut. Frontend memakai flow itu.

Endpoint yang dipakai:
    OAuth authorize : https://accounts.google.com/o/oauth2/v2/auth
    OAuth token     : https://oauth2.googleapis.com/token
    OAuth revoke    : https://oauth2.googleapis.com/revoke
    Drive files     : https://www.googleapis.com/drive/v3/files
    Drive upload    : https://www.googleapis.com/upload/drive/v3/files
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.gdrive_config import get_gdrive_config

logger = logging.getLogger(__name__)

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
DRIVE_ABOUT_URL = "https://www.googleapis.com/drive/v3/about"

FOLDER_MIME = "application/vnd.google-apps.folder"

REQUEST_TIMEOUT = httpx.Timeout(60.0, connect=15.0)


class GoogleError(Exception):
    """Gagal memanggil API Google — diterjemahkan jadi pesan ramah."""


# ── Enkripsi token di DB ─────────────────────────────────────────────────
def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.JWT_SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(cipher: str) -> str:
    try:
        return _fernet().decrypt(cipher.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError) as exc:
        raise GoogleError("Token Google tidak bisa didekripsi.") from exc


# ── Konfigurasi ──────────────────────────────────────────────────────────
def is_configured() -> bool:
    """Google Drive siap dipakai? Butuh client id + secret + redirect URI."""
    return get_gdrive_config().is_ready


def has_api_key() -> bool:
    """API key project Google Cloud sudah diisi?"""
    return get_gdrive_config().api_key_present


async def check_api_key(api_key: Optional[str] = None) -> dict[str, Any]:
    """Periksa API key project: valid? Drive API aktif di project itu?

    API key tidak bisa menulis ke Drive (hanya data publik), tapi berguna
    sebagai indikator health: key valid + Drive API enabled di project
    yang sama dengan OAuth client.
    """
    key = api_key if api_key is not None else get_gdrive_config().api_key
    key = key.strip()
    if not key:
        return {
            "valid": False,
            "drive_api_enabled": False,
            "project_number": None,
            "message": "API key Google belum diisi.",
        }

    params = {"fields": "files(id)", "pageSize": "1", "key": key}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(DRIVE_FILES_URL, params=params)
    except httpx.HTTPError as exc:
        return {
            "valid": False,
            "drive_api_enabled": False,
            "project_number": None,
            "message": f"Gagal menghubungi Google Drive: {exc}",
        }

    if resp.status_code == 200:
        return {
            "valid": True,
            "drive_api_enabled": True,
            "project_number": None,
            "message": "API key valid dan Google Drive API aktif.",
        }

    try:
        payload = resp.json()
        err = payload.get("error") or {}
        message = err.get("message") or resp.text[:200]
    except ValueError:
        message = resp.text[:200]

    if resp.status_code == 400:
        return {
            "valid": False,
            "drive_api_enabled": False,
            "project_number": None,
            "message": f"API key ditolak Google: {message}",
        }

    lowered = message.lower()

    # 403 "insufficientFilePermissions" / "does not have sufficient permissions"
    # = key sah, tapi endpoint ini butuh identitas user — artinya Drive API
    # sudah aktif di project tersebut.
    if (
        "insufficientfilepermissions" in lowered
        or "sufficient permissions" in lowered
        or "insufficient permission" in lowered
        or "api keys are not supported" in lowered
    ):
        return {
            "valid": True,
            "drive_api_enabled": True,
            "project_number": None,
            "message": "API key valid dan Google Drive API aktif.",
        }

    # Pesan "Drive API has not been used in project 1234567890 before or it
    # is disabled" memuat nomor project — berguna untuk langkah konfigurasi.
    project_number = None
    match = re.search(r"project\s+(\d+)", lowered)
    if match:
        project_number = match.group(1)

    return {
        "valid": True,
        "drive_api_enabled": False,
        "project_number": project_number,
        "message": (
            "API key valid, tapi Google Drive API belum diaktifkan di project "
            f"{project_number or 'tersebut'}. {message}"
        ),
    }


def build_authorize_url(state: str) -> str:
    """URL consent Google.

    ``access_type=offline`` + ``prompt=consent`` supaya Google MEMBERI
    refresh token (tanpa ini, refresh token hanya diberikan saat consent
    pertama).
    """
    params = {
        "client_id": get_gdrive_config().client_id,
        "redirect_uri": get_gdrive_config().redirect_uri,
        "response_type": "code",
        "scope": get_gdrive_config().scopes,
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    return f"{GOOGLE_AUTHORIZE_URL}?{urlencode(params)}"


async def _token_request(payload: dict[str, str]) -> dict[str, Any]:
    data = {k: v for k, v in payload.items() if v}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=data)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal menghubungi server token Google: {exc}") from exc

    if resp.status_code != 200:
        logger.warning("Google token endpoint %s: %s", resp.status_code, resp.text[:400])
        raise GoogleError("Google menolak permintaan token. Periksa client id/secret.")
    try:
        return resp.json()
    except ValueError as exc:
        raise GoogleError("Respons token Google tidak valid.") from exc


async def exchange_code(code: str) -> dict[str, Any]:
    """Tukar authorization code jadi access token + refresh token."""
    cfg = get_gdrive_config()
    return await _token_request(
        {
            "code": code,
            "client_id": cfg.client_id,
            "client_secret": cfg.client_secret,
            "redirect_uri": cfg.redirect_uri,
            "grant_type": "authorization_code",
        }
    )


async def refresh_access_token(refresh_token: str) -> dict[str, Any]:
    """Perbarui access token dari refresh token."""
    cfg = get_gdrive_config()
    return await _token_request(
        {
            "refresh_token": refresh_token,
            "client_id": cfg.client_id,
            "client_secret": cfg.client_secret,
            "grant_type": "refresh_token",
        }
    )


async def revoke_token(token: str) -> None:
    """Cabut akses token di sisi Google (best-effort, error diabaikan)."""
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            await client.post(GOOGLE_REVOKE_URL, data={"token": token})
    except httpx.HTTPError as exc:
        logger.warning("Gagal revoke token Google: %s", exc)


async def get_about(access_token: str) -> dict[str, str]:
    """Ambil profil akun Google yang terhubung (email + nama)."""
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {"fields": "user(emailAddress,displayName)"}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(DRIVE_ABOUT_URL, headers=headers, params=params)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal menghubungi Google Drive: {exc}") from exc

    if resp.status_code != 200:
        raise GoogleError(_drive_error(resp))
    data = resp.json()
    user = data.get("user") or {}
    return {
        "email": user.get("emailAddress") or "",
        "name": user.get("displayName") or "",
    }


# ── Folder & file ────────────────────────────────────────────────────────
async def find_folder(access_token: str, name: str, parent_id: str) -> Optional[str]:
    """Cari folder (belum di-trash) dengan nama tertentu di bawah parent."""
    headers = {"Authorization": f"Bearer {access_token}"}
    escaped = name.replace("'", r"\'")
    query = (
        f"name = '{escaped}' "
        f"and '{parent_id}' in parents "
        f"and mimeType = '{FOLDER_MIME}' "
        f"and trashed = false"
    )
    params = {"q": query, "fields": "files(id,name)", "spaces": "drive", "pageSize": "10"}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.get(DRIVE_FILES_URL, headers=headers, params=params)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal mencari folder Drive: {exc}") from exc

    if resp.status_code != 200:
        raise GoogleError(_drive_error(resp))
    files = resp.json().get("files") or []
    return files[0].get("id") if files else None


async def create_folder(access_token: str, name: str, parent_id: str) -> str:
    """Buat folder baru dan kembalikan file id-nya."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.post(DRIVE_FILES_URL, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal membuat folder Drive: {exc}") from exc

    if resp.status_code not in (200, 201):
        raise GoogleError(_drive_error(resp))
    return resp.json()["id"]


async def upload_file(
    access_token: str,
    name: str,
    parent_id: str,
    data: bytes,
    mime_type: str = "application/octet-stream",
    description: str = "",
) -> dict[str, Any]:
    """Upload file ke folder tertentu (resumable upload, satu chunk).

    Multipart upload Drive cuma aman sampai 5 MB, sedangkan batas file
    Arsip Pintar 10 MB — jadi pakai resumable session.
    """
    metadata: dict[str, Any] = {"name": name, "parents": [parent_id]}
    if mime_type:
        metadata["mimeType"] = mime_type
    if description:
        metadata["description"] = description[:1000]

    auth = {"Authorization": f"Bearer {access_token}"}
    create_headers = {
        **auth,
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": mime_type or "application/octet-stream",
        "X-Upload-Content-Length": str(len(data)),
    }
    create_params = {"uploadType": "resumable", "fields": "id,name,webViewLink"}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.post(
                DRIVE_UPLOAD_URL, headers=create_headers, params=create_params, json=metadata
            )
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal memulai upload Drive: {exc}") from exc

    if resp.status_code not in (200, 201):
        raise GoogleError(_drive_error(resp))

    location = resp.headers.get("Location")
    if not location:
        raise GoogleError("Google tidak mengembalikan URL upload.")

    put_headers = {
        **auth,
        "Content-Type": mime_type or "application/octet-stream",
        "Content-Length": str(len(data)),
    }
    if data:
        put_headers["Content-Range"] = f"bytes 0-{len(data) - 1}/{len(data)}"
    else:
        put_headers["Content-Range"] = "bytes */0"

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.put(location, headers=put_headers, content=data)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal mengunggah file ke Drive: {exc}") from exc

    if resp.status_code not in (200, 201):
        raise GoogleError(_drive_error(resp))
    return resp.json()


async def move_file(
    access_token: str,
    file_id: str,
    add_parent: str,
    remove_parent: Optional[str] = None,
) -> None:
    """Pindahkan file ke folder lain (ubah parent)."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    params: dict[str, str] = {"addParents": add_parent}
    if remove_parent:
        params["removeParents"] = remove_parent
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.patch(
                f"{DRIVE_FILES_URL}/{file_id}", headers=headers, params=params
            )
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal memindahkan file Drive: {exc}") from exc

    if resp.status_code not in (200, 201):
        raise GoogleError(_drive_error(resp))


async def trash_file(access_token: str, file_id: str) -> None:
    """Pindahkan file ke sampah (dipakai saat dokumen dihapus)."""
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            resp = await client.patch(
                f"{DRIVE_FILES_URL}/{file_id}", headers=headers, json={"trashed": True}
            )
    except httpx.HTTPError as exc:
        raise GoogleError(f"Gagal menghapus file Drive: {exc}") from exc
    if resp.status_code not in (200, 201, 204):
        raise GoogleError(_drive_error(resp))


def _drive_error(resp: httpx.Response) -> str:
    """Terjemahkan error Drive jadi pesan yang bisa dibaca user."""
    try:
        payload = resp.json()
        msg = payload.get("error", {}).get("message") or payload.get("error_description")
    except ValueError:
        msg = resp.text[:200]
    if resp.status_code == 401:
        return "Token Google sudah tidak valid. Hubungkan ulang Google Drive."
    if resp.status_code == 403:
        return f"Google Drive menolak permintaan: {msg or 'izin tidak cukup'}."
    return f"Google Drive error ({resp.status_code}): {msg or 'permintaan gagal'}."


def web_view_link(file_id: str) -> str:
    return f"https://drive.google.com/file/d/{file_id}/view"


def build_state(payload: dict[str, str]) -> str:
    """State terenkripsi (Fernet) — mencegah open redirect & CSRF."""
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return _fernet().encrypt(raw).decode("ascii")


def read_state(state: str, ttl_seconds: int = 600) -> dict[str, str]:
    try:
        raw = _fernet().decrypt(state.encode("ascii"), ttl=ttl_seconds)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise GoogleError("Parameter state tidak valid atau sudah kedaluwarsa.") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GoogleError("Parameter state rusak.") from exc
    if not isinstance(data, dict):
        raise GoogleError("Parameter state rusak.")
    return {str(k): str(v) for k, v in data.items()}


__all__ = [
    "GoogleError",
    "build_authorize_url",
    "build_state",
    "check_api_key",
    "create_folder",
    "decrypt_secret",
    "encrypt_secret",
    "exchange_code",
    "find_folder",
    "get_about",
    "has_api_key",
    "is_configured",
    "move_file",
    "read_state",
    "refresh_access_token",
    "revoke_token",
    "trash_file",
    "upload_file",
    "web_view_link",
]
