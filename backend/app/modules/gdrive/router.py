"""Endpoint integrasi Google Drive per-user.

Alur connect:
  1. FE (punya JWT) memanggil ``POST /api/auth/google/connect-ticket`` →
     backend buat tiket sekali-pakai.
  2. FE mengarahkan browser ke ``GET /api/auth/google/connect?ticket=…``
     (top-level navigation, supaya cookie state bisa dibuat).
  3. Backend redirect ke halaman consent Google.
  4. Google redirect ke ``GET /api/auth/google/callback`` milik BACKEND.
  5. Backend tukar code → token, simpan refresh token (terenkripsi) di DB,
     lalu redirect browser ke halaman pengaturan FE.

Catatan: Google Drive API tidak menerima API key untuk menulis file —
selalu butuh OAuth 2.0 supaya file masuk ke Drive milik user tersebut.
"""

from __future__ import annotations

import logging
import secrets
import time
import uuid
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependencies import CurrentUser, get_current_user, get_db
from app.core import gdrive
from app.core import gdrive_config
from app.core.config import settings
from app.core.sso import safe_frontend_redirect
from app.modules.gdrive import service
from app.modules.gdrive.schemas import (
    GoogleAuthorizeOut,
    GoogleConnectTicketOut,
    GoogleDriveStatusOut,
    GoogleSyncResultOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/google", tags=["Google Drive"])

STATE_COOKIE_NAME = "arsip_gdrive_state"
STATE_COOKIE_PATH = "/api/auth/google"
FE_SETTINGS_PATH = "/settings"

#: Tiket sekali-pakai untuk memulai OAuth (user_id → ticket).
_TICKETS: dict[str, tuple[float, str]] = {}
TICKET_TTL_SECONDS = 300

#: Cache hasil cek API key (google_project → (waktu, hasil)).
_API_KEY_CACHE: dict[str, tuple[float, dict]] = {}
API_KEY_CACHE_TTL_SECONDS = 300


def _prune_tickets() -> None:
    now = time.time()
    for key in [k for k, (exp, _) in _TICKETS.items() if exp < now]:
        _TICKETS.pop(key, None)


def _issue_ticket(user_id: str) -> str:
    _prune_tickets()
    ticket = secrets.token_urlsafe(32)
    _TICKETS[ticket] = (time.time() + TICKET_TTL_SECONDS, user_id)
    return ticket


def _consume_ticket(ticket: str) -> Optional[str]:
    _prune_tickets()
    entry = _TICKETS.pop(ticket, None)
    if not entry:
        return None
    return entry[1]


def _clear_state_cookie(response: RedirectResponse) -> None:
    response.delete_cookie(STATE_COOKIE_NAME, path=STATE_COOKIE_PATH)


async def _api_key_status() -> dict:
    """Cek API key project Google (di-cache agar tidak memanggil Google terus-menerus)."""
    key = gdrive_config.get_gdrive_config().api_key
    if not key:
        return {
            "valid": False,
            "drive_api_enabled": False,
            "project_number": None,
            "message": "API key Google belum diisi.",
        }

    cached = _API_KEY_CACHE.get(key)
    now = time.time()
    if cached and cached[0] > now:
        return cached[1]

    result = await gdrive.check_api_key(key)
    _API_KEY_CACHE[key] = (now + API_KEY_CACHE_TTL_SECONDS, result)
    return result


def _fe_redirect(message: str, ok: bool = False) -> RedirectResponse:
    """Balik ke halaman pengaturan FE dengan pesan status."""
    base = settings.FRONTEND_URL.rstrip("/")
    key = "google" if ok else "google_error"
    return RedirectResponse(
        f"{base}{FE_SETTINGS_PATH}?{key}={quote(message)}",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/authorize", response_model=GoogleAuthorizeOut)
async def google_authorize(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> GoogleAuthorizeOut:
    """Informasi endpoint authorize Google + health-check API key project.

    Dipakai admin untuk memastikan konfigurasi sudah benar sebelum user
    menekan tombol "Hubungkan Google Drive". Cookie state ikut di-set supaya
    URL yang dikembalikan bisa langsung dibuka di browser.
    """
    cfg = gdrive_config.get_gdrive_config()
    configured = cfg.is_ready
    api_status = await _api_key_status()

    authorize_url = None
    if configured:
        nonce = secrets.token_urlsafe(24)
        state = gdrive.build_state({"n": nonce, "u": current.user_id})
        authorize_url = gdrive.build_authorize_url(state)
        response.set_cookie(
            STATE_COOKIE_NAME,
            nonce,
            max_age=600,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path=STATE_COOKIE_PATH,
        )

    if configured:
        message = "Siap. User bisa connect lewat tombol di halaman Pengaturan."
    elif api_status.get("valid"):
        message = (
            "API key valid dan Drive API aktif, tapi Google mewajibkan OAuth "
            "Client ID + Client Secret untuk menulis ke Drive user. Tambahkan "
            "Client ID & Client Secret di halaman Pengaturan admin."
        )
    else:
        message = api_status.get("message") or "Google Drive belum dikonfigurasi."

    return GoogleAuthorizeOut(
        configured=configured,
        authorize_url=authorize_url,
        client_id=cfg.client_id or None,
        redirect_uri=cfg.redirect_uri or None,
        scopes=cfg.scopes,
        api_key_valid=api_status.get("valid"),
        drive_api_enabled=api_status.get("drive_api_enabled"),
        message=message,
    )


@router.get("/status", response_model=GoogleDriveStatusOut)
async def google_status(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> GoogleDriveStatusOut:
    """Status koneksi Google Drive user yang sedang login."""
    user_id = uuid.UUID(current.user_id)
    cfg = gdrive_config.get_gdrive_config()
    configured = cfg.is_ready
    connected = False
    google_email = None

    if configured:
        record = await service.get_token(db, user_id)
        connected = record is not None
        google_email = record.google_email if record else None

    synced_count = 0
    last_synced = None
    if connected:
        synced_count, last_synced = await service.count_synced(db, user_id)

    api_status = await _api_key_status()

    return GoogleDriveStatusOut(
        enabled=cfg.enabled,
        configured=configured,
        connected=connected,
        google_email=google_email,
        root_folder=cfg.root_folder or "Arsip Pintar",
        folder_labels=list(service.FOLDER_LABELS),
        synced_count=synced_count,
        last_synced_at=last_synced.isoformat() if last_synced else None,
        api_key_present=gdrive.has_api_key(),
        api_key_valid=api_status.get("valid"),
        drive_api_enabled=api_status.get("drive_api_enabled"),
        api_key_message=api_status.get("message"),
    )


@router.post("/connect-ticket", response_model=GoogleConnectTicketOut)
async def google_connect_ticket(
    current: CurrentUser = Depends(get_current_user),
) -> GoogleConnectTicketOut:
    """Buat tiket sekali-pakai untuk memulai alur OAuth."""
    if not gdrive.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Drive belum dikonfigurasi di server ini.",
        )
    return GoogleConnectTicketOut(ticket=_issue_ticket(current.user_id))


@router.get("/connect")
async def google_connect(request: Request, ticket: str = ""):
    """Mulai alur OAuth — redirect browser ke consent Google."""
    if not gdrive.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Drive belum dikonfigurasi di server ini.",
        )

    user_id = _consume_ticket(ticket)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiket koneksi tidak valid atau sudah kedaluwarsa. Muat ulang halaman.",
        )

    nonce = secrets.token_urlsafe(24)
    state = gdrive.build_state({"n": nonce, "u": user_id})

    response = RedirectResponse(
        gdrive.build_authorize_url(state), status_code=status.HTTP_302_FOUND
    )
    response.set_cookie(
        STATE_COOKIE_NAME,
        nonce,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path=STATE_COOKIE_PATH,
    )
    return response


@router.get("/callback")
async def google_callback(
    request: Request,
    db: AsyncSession = Depends(get_db),
    code: str = "",
    state: str = "",
    error: str = "",
):
    """Callback dari Google — tukar code jadi token dan simpan."""
    if not gdrive.is_configured():
        return _fe_redirect("Google Drive belum dikonfigurasi di server ini.")

    try:
        state_data = gdrive.read_state(state) if state else {}
    except gdrive.GoogleError:
        state_data = {}

    def fail(message: str) -> RedirectResponse:
        response = _fe_redirect(message)
        _clear_state_cookie(response)
        return response

    if error:
        return fail(f"Google menolak permintaan: {error}.")
    if not code or not state_data:
        return fail("Parameter callback dari Google tidak lengkap.")

    cookie_nonce = request.cookies.get(STATE_COOKIE_NAME)
    if not cookie_nonce or not secrets.compare_digest(cookie_nonce, state_data.get("n", "")):
        return fail("Sesi koneksi Google tidak valid atau sudah kedaluwarsa.")

    try:
        user_id = uuid.UUID(state_data.get("u", ""))
    except (ValueError, TypeError):
        return fail("Sesi koneksi Google tidak valid.")

    try:
        payload = await gdrive.exchange_code(code)
        record = await service.store_token(db, user_id, payload)
    except gdrive.GoogleError as exc:
        return fail(str(exc))
    except Exception:
        logger.exception("Gagal menyimpan token Google")
        return fail("Gagal menyimpan koneksi Google. Coba lagi.")

    logger.info("Google Drive terhubung untuk user %s", user_id)
    response = _fe_redirect(record.google_email or "terhubung", ok=True)
    _clear_state_cookie(response)
    return response


@router.delete("/disconnect")
async def google_disconnect(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """Putuskan akun Google user."""
    await service.disconnect(db, uuid.UUID(current.user_id))
    return {"ok": True, "message": "Google Drive diputuskan."}


@router.post("/sync", response_model=GoogleSyncResultOut)
async def google_sync(
    db: AsyncSession = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> GoogleSyncResultOut:
    """Sinkronkan dokumen lama yang belum tersalin ke Google Drive."""
    if not gdrive.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Drive belum dikonfigurasi di server ini.",
        )
    user_id = uuid.UUID(current.user_id)
    result = await service.sync_all_documents(db, user_id)
    return GoogleSyncResultOut(**result)
