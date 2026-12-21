"""Endpoint SSO (OIDC Authorization Code + PKCE).

Alur:
  1. FE mengarahkan browser ke ``GET /api/auth/sso/start`` (top-level
     navigation, jadi cookie state bisa dibuat tanpa CORS).
  2. Backend redirect ke provider SSO.
  3. Provider redirect ke ``GET /api/auth/sso/callback`` milik BACKEND.
  4. Backend tukar code → token, ambil userinfo, buat/cari user lokal,
     lalu redirect browser ke FE dengan kode sekali-pakai.
  5. FE menukar kode itu jadi token lewat ``POST /api/auth/sso/exchange``.

Token tidak pernah muncul di URL — hanya kode sekali-pakai yang lewat,
dan kodenya langsung ditukar jadi token lewat body respons.
"""

from __future__ import annotations

import logging
import secrets
from typing import Optional
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependencies import get_db
from app.core.config import settings
from app.core.security import create_access_token, create_refresh_token
from app.core.sso import (
    SsoError,
    build_authorize_url,
    build_state,
    consume_handoff,
    create_handoff,
    domain_allowed,
    exchange_code,
    extract_identity,
    fetch_userinfo,
    get_sso_config,
    pkce_pair,
    read_state,
    safe_frontend_redirect,
    safe_return_path,
)
from app.modules.sso.schemas import SsoExchangeIn, SsoExchangeOut, SsoStatusOut
from app.modules.sso.service import find_or_create_sso_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/sso", tags=["SSO"])

STATE_COOKIE_NAME = "arsip_sso_state"
STATE_COOKIE_PATH = "/api/auth/sso"
FE_LOGIN_PATH = "/login"


def _clear_state_cookie(response: RedirectResponse) -> None:
    response.delete_cookie(STATE_COOKIE_NAME, path=STATE_COOKIE_PATH)


def _error_redirect(
    message: str,
    fe_redirect: Optional[str] = None,
    return_path: str = "",
) -> RedirectResponse:
    """Balik ke halaman FE dengan pesan error di query param.

    Alur SSO pakai top-level navigation, jadi error tidak bisa ditangkap FE
    lewat interceptor — tanpa redirect ini user hanya melihat JSON mentah.
    """
    if fe_redirect:
        parts = urlsplit(fe_redirect)
        base = f"{parts.scheme}://{parts.netloc}"
    else:
        base = settings.FRONTEND_URL.rstrip("/")
    path = return_path or FE_LOGIN_PATH
    return RedirectResponse(
        f"{base}{path}?sso_error={quote(message)}",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/status", response_model=SsoStatusOut)
async def sso_status() -> SsoStatusOut:
    """Status SSO publik — FE pakai untuk menampilkan tombol SSO."""
    cfg = get_sso_config()
    hint = ""
    if cfg.authorize_url:
        hint = urlsplit(cfg.authorize_url).netloc
    return SsoStatusOut(
        enabled=cfg.enabled,
        ready=cfg.is_ready,
        button_label=cfg.button_label or "Login dengan SSO",
        provider_hint=hint,
    )


@router.get("/start")
async def sso_start(
    request: Request,
    redirect_uri: Optional[str] = None,
    return_path: Optional[str] = None,
):
    """Mulai alur SSO — redirect browser ke provider."""
    cfg = get_sso_config()
    if not cfg.is_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SSO belum dikonfigurasi. Hubungi administrator.",
        )

    try:
        fe_redirect = safe_frontend_redirect(redirect_uri)
    except SsoError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    nonce = secrets.token_urlsafe(24)
    verifier, challenge = pkce_pair()
    state = build_state(nonce, verifier, fe_redirect, safe_return_path(return_path))
    authorize_url = build_authorize_url(cfg, state, challenge)

    response = RedirectResponse(authorize_url, status_code=status.HTTP_302_FOUND)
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
async def sso_callback(
    request: Request,
    db: AsyncSession = Depends(get_db),
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    """Callback dari provider SSO — tukar code jadi sesi lokal."""
    cfg = get_sso_config()

    # Dibaca lebih dulu supaya error bisa dikembalikan ke origin FE yang
    # benar (bukan JSON mentah).
    fe_redirect: Optional[str] = None
    try:
        state_data = read_state(state) if state else {}
    except SsoError:
        state_data = {}
    if state_data.get("r"):
        try:
            fe_redirect = safe_frontend_redirect(state_data["r"])
        except SsoError:
            fe_redirect = None
    return_path = safe_return_path(state_data.get("p"))

    def fail(message: str) -> RedirectResponse:
        response = _error_redirect(message, fe_redirect, return_path)
        _clear_state_cookie(response)
        return response

    if not cfg.is_ready:
        return fail("SSO belum dikonfigurasi.")
    if error:
        return fail(f"Login SSO gagal: {error}")
    if not code or not state:
        return fail("Parameter code atau state tidak lengkap.")
    if not state_data:
        return fail("Parameter state tidak valid atau sudah kedaluwarsa.")

    cookie_nonce = request.cookies.get(STATE_COOKIE_NAME)
    if not cookie_nonce or not secrets.compare_digest(cookie_nonce, state_data.get("n", "")):
        return fail("Sesi login SSO tidak valid atau sudah kedaluwarsa. Silakan coba lagi.")

    verifier = state_data.get("v", "")
    if not verifier or not fe_redirect:
        return fail("Sesi login SSO tidak valid.")

    try:
        provider_token = await exchange_code(cfg, code, verifier)
        userinfo = await fetch_userinfo(cfg, provider_token)
        email, nama, subject = extract_identity(userinfo)
    except SsoError as exc:
        return fail(str(exc))

    if not domain_allowed(cfg, email):
        return fail("Domain email ini tidak diizinkan untuk login SSO.")
    try:
        user, created = await find_or_create_sso_user(
            db, email, nama, subject, auto_register=cfg.auto_register
        )
    except SsoError as exc:
        return fail(str(exc))
    await db.commit()

    access_token = create_access_token(str(user.id), user.email)
    refresh_token = create_refresh_token(str(user.id), user.email)
    handoff_code = create_handoff(
        {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "email": user.email,
            "created": created,
        }
    )

    logger.info("Login SSO berhasil untuk %s (user baru: %s)", user.email, created)

    separator = "&" if urlsplit(fe_redirect).query else "?"
    response = RedirectResponse(
        f"{fe_redirect}{separator}code={handoff_code}", status_code=status.HTTP_302_FOUND
    )
    _clear_state_cookie(response)
    return response


@router.post("/exchange", response_model=SsoExchangeOut)
async def sso_exchange(payload: SsoExchangeIn):
    """Tukar kode sekali-pakai dari callback menjadi token JWT."""
    data = consume_handoff(payload.code)
    if not data:
        raise HTTPException(
            status_code=400,
            detail="Kode login SSO tidak valid atau sudah kedaluwarsa. Silakan coba lagi.",
        )
    return SsoExchangeOut(
        access_token=data["access_token"],
        refresh_token=data["refresh_token"],
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRES_MIN * 60,
        created=bool(data.get("created")),
        email=data.get("email"),
    )
