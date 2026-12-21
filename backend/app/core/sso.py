"""SSO / OIDC (Authorization Code + PKCE) untuk Arsip Pintar.

Konfigurasi terdiri dari dua lapis:

1. **Environment variable** — baseline (lihat ``app/core/config.py``).
2. **Override file JSON di disk** (``settings.SSO_CONFIG_FILE``) — layer yang
   dikelola admin lewat UI ``/admin/sso``. Efektif: env << file.

Tanpa perubahan skema DB: identitas SSO dicocokkan berdasarkan ``email``
(kolom unik di ``users_arsip``). User baru yang dibuat otomatis menerima
password acak yang tidak pernah dikitabkan, sehingga login email/password
tetap bisa dipakai setelah admin mengatur password lewat panel
``/admin/users``.

Catatan deployment: handoff token antar callback → frontend disimpan di
memori proses (``_HANDOFF``). Backend dijalankan satu worker (``uvicorn``
tanpa ``--workers``), jadi konsisten. Kalau someday diskalakan horizontal,
simpan store ini di Redis.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field, field_validator

from app.core.config import settings

logger = logging.getLogger(__name__)

# Umur state & handoff (detik).
STATE_TTL_SECONDS = 600
HANDOFF_TTL_SECONDS = 120

# Kunci yang boleh di-override admin lewat file JSON.
OVERRIDE_KEYS = frozenset(
    {
        "enabled",
        "client_id",
        "client_secret",
        "authorize_url",
        "token_url",
        "userinfo_url",
        "redirect_uri",
        "scopes",
        "allowed_domains",
        "button_label",
        "auto_register",
    }
)

FE_SSO_CALLBACK_PATH = "/sso/callback"


class SsoError(Exception):
    """Kegagalan pada alur SSO — pesan aman untuk ditampilkan ke user."""


class SsoConfig(BaseModel):
    """Konfigurasi SSO efektif (env + override file digabung)."""

    enabled: bool = False
    client_id: str = ""
    client_secret: str = ""
    authorize_url: str = ""
    token_url: str = ""
    userinfo_url: str = ""
    redirect_uri: str = ""
    scopes: str = "openid email profile"
    allowed_domains: list[str] = Field(default_factory=list)
    button_label: str = "Login dengan SSO"
    auto_register: bool = True

    @field_validator("allowed_domains", mode="before")
    @classmethod
    def _split_domains(cls, v):
        if v is None or v == "":
            return []
        if isinstance(v, str):
            return [s.strip().lower().lstrip("@") for s in v.split(",") if s.strip()]
        if isinstance(v, list):
            return [str(s).strip().lower().lstrip("@") for s in v if str(s).strip()]
        return v

    @property
    def is_ready(self) -> bool:
        """True kalau konfigurasi cukup lengkap untuk menjalankan alur."""
        return bool(
            self.enabled
            and self.client_id
            and self.authorize_url
            and self.token_url
            and self.userinfo_url
            and self.redirect_uri
        )


# ── Konfigurasi: env + file override ────────────────────────────────────
def keycloak_endpoints() -> dict[str, str]:
    """Turunkan endpoint OIDC dari KEYCLOAK_URL + KEYCLOAK_REALM.

    Menghemat konfigurasi: cukup isi base URL dan nama realm, endpoint
    authorize/token/userinfo ikut terbentuk mengikuti layout standar
    Keycloak. Kosong kalau KEYCLOAK_URL atau KEYCLOAK_REALM tidak diisi.
    """
    base = (settings.KEYCLOAK_URL or "").strip().rstrip("/")
    realm = (settings.KEYCLOAK_REALM or "").strip().strip("/")
    if not base or not realm:
        return {}
    prefix = f"{base}/realms/{realm}/protocol/openid-connect"
    return {
        "authorize_url": f"{prefix}/auth",
        "token_url": f"{prefix}/token",
        "userinfo_url": f"{prefix}/userinfo",
    }


def _explicit_endpoint(value: str, derived: str) -> str:
    """Pakai nilai ``SSO_*`` kalau itu endpoint lengkap.

    Nilai seperti ``https://sso.sinflab.my.id`` (host tanpa path) bukan
    endpoint userinfo — kalau dipakai apa adanya, alur SSO gagal saat
    provider mengembalikan 404. Nilai seperti itu diabaikan dan pakai
    endpoint turunan dari KEYCLOAK_URL/REALM.
    """
    v = (value or "").strip()
    if not v:
        return derived
    parts = urlsplit(v)
    if not parts.path or parts.path == "/":
        return derived
    return v


def _env_config() -> SsoConfig:
    kc = keycloak_endpoints()
    client_id = settings.SSO_CLIENT_ID.strip() or settings.KEYCLOAK_AUTHZ_CLIENT_ID.strip()
    if not client_id:
        client_id = settings.KEYCLOAK_CLIENT_ID.strip()
    client_secret = settings.SSO_CLIENT_SECRET.strip() or settings.KEYCLOAK_CLIENT_SECRET.strip()
    return SsoConfig(
        enabled=settings.SSO_ENABLED,
        client_id=client_id,
        client_secret=client_secret,
        authorize_url=_explicit_endpoint(settings.SSO_AUTHORIZE_URL, kc.get("authorize_url", "")),
        token_url=_explicit_endpoint(settings.SSO_TOKEN_URL, kc.get("token_url", "")),
        userinfo_url=_explicit_endpoint(settings.SSO_USERINFO_URL, kc.get("userinfo_url", "")),
        redirect_uri=settings.SSO_REDIRECT_URI,
        scopes=settings.SSO_SCOPES,
        allowed_domains=list(settings.SSO_ALLOWED_DOMAINS),
        button_label=settings.SSO_BUTTON_LABEL,
        auto_register=settings.SSO_AUTO_REGISTER,
    )


def config_path() -> Path:
    return Path(settings.SSO_CONFIG_FILE)


def read_overrides() -> dict[str, Any]:
    path = config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError, OSError):
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("File konfigurasi SSO %s bukan JSON valid — diabaikan.", path)
        return {}
    if not isinstance(data, dict):
        logger.warning("File konfigurasi SSO %s harus berisi object — diabaikan.", path)
        return {}
    return {k: v for k, v in data.items() if k in OVERRIDE_KEYS}


_config_cache: tuple[Optional[float], SsoConfig] | None = None


def get_sso_config() -> SsoConfig:
    """Konfigurasi efektif. Cache di-invalidasi otomatis saat file berubah."""
    global _config_cache

    path = config_path()
    try:
        mtime: Optional[float] = path.stat().st_mtime
    except OSError:
        mtime = None

    if _config_cache is not None and _config_cache[0] == mtime:
        return _config_cache[1]

    base = _env_config()
    overrides = read_overrides()
    merged = base.model_copy()
    if overrides:
        try:
            merged = SsoConfig(**{**base.model_dump(), **overrides})
        except Exception:
            logger.exception("Override konfigurasi SSO tidak valid — memakai nilai env.")
            merged = base

    _config_cache = (mtime, merged)
    return merged


def save_sso_overrides(patch: dict[str, Any]) -> SsoConfig:
    """Simpan override admin ke file JSON dan kembalikan konfigurasi efektif."""
    clean = {k: v for k, v in patch.items() if k in OVERRIDE_KEYS}
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return get_sso_config()


def reset_sso_overrides() -> SsoConfig:
    """Hapus file override — konfigurasi kembali ke nilai env."""
    path = config_path()
    try:
        path.unlink()
    except (FileNotFoundError, OSError):
        pass
    return get_sso_config()


def mask_secret(value: str) -> str:
    """Samarkan secret untuk ditampilkan di UI admin."""
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * 6}({len(value)} karakter)"


# ── Redirect frontend (proteksi open-redirect) ───────────────────────────
def allowed_frontend_origins() -> set[str]:
    """Origin FE yang boleh jadi tujuan redirect setelah callback."""
    origins: set[str] = set()
    candidates = [settings.FRONTEND_URL, *settings.cors_origin_list]
    for raw in candidates:
        if not raw or raw == "*":
            continue
        parts = urlsplit(raw.strip())
        if parts.scheme and parts.netloc:
            origins.add(f"{parts.scheme}://{parts.netloc}")
    return origins


def safe_frontend_redirect(candidate: Optional[str]) -> str:
    """Validasi tujuan redirect ke FE. Hanya origin FE terdaftar yang boleh.

    Tanpa validasi ini, penyerang bisa menautkan ``redirect_uri`` ke domain
    miliknya dan mencuri token hasil SSO (open redirect).
    """
    if not candidate:
        base = settings.FRONTEND_URL.rstrip("/")
        return f"{base}{FE_SSO_CALLBACK_PATH}"

    parts = urlsplit(candidate)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in allowed_frontend_origins():
        raise SsoError("Redirect tidak diizinkan.")
    return candidate


def safe_return_path(candidate: Optional[str]) -> str:
    """Validasi path FE untuk halaman kembali (mis. ``/login`` atau ``/register``).

    Harus path relatif yang diawali ``/`` dan tanpa ``//`` — supaya tidak
    bisa dipakai untuk mengarahkan browser ke domain lain.
    """
    if not candidate:
        return ""
    path = candidate.strip()
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        return ""
    if "://" in path:
        return ""
    return path


# ── PKCE + state ─────────────────────────────────────────────────────────
def pkce_pair() -> tuple[str, str]:
    """Buat (code_verifier, code_challenge) untuk PKCE S256."""
    verifier = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.JWT_SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def build_state(nonce: str, code_verifier: str, redirect_uri: str, return_path: str = "") -> str:
    """Buat parameter ``state`` yang terenkripsi (AES-GCM via Fernet).

    Isinya: nonce pengikat browser + PKCE code_verifier + tujuan redirect
    + path FE untuk kembali kalau alur gagal.
    Enkripsi (bukan cuma signing) supaya code_verifier tidak bocor ke
    provider atau log URL.
    """
    payload = json.dumps(
        {
            "n": nonce,
            "v": code_verifier,
            "r": redirect_uri,
            "p": return_path,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    return _fernet().encrypt(payload).decode("ascii")


def read_state(state: str) -> dict[str, str]:
    """Baca parameter ``state``. Raise ``SsoError`` kalau tidak valid/expired."""
    try:
        raw = _fernet().decrypt(state.encode("ascii"), ttl=STATE_TTL_SECONDS)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise SsoError("Parameter state tidak valid atau sudah kedaluwarsa.") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SsoError("Parameter state rusak.") from exc
    if not isinstance(data, dict):
        raise SsoError("Parameter state rusak.")
    return {str(k): str(v) for k, v in data.items()}


# ── Handoff token (callback → frontend) ──────────────────────────────────
_handoff: dict[str, tuple[float, dict[str, Any]]] = {}


def _prune_handoff() -> None:
    now = time.monotonic()
    expired = [k for k, (exp, _) in _handoff.items() if exp < now]
    for key in expired:
        _handoff.pop(key, None)


def create_handoff(payload: dict[str, Any]) -> str:
    """Simpan payload singkat dan kembalikan kode sekali-pakai."""
    _prune_handoff()
    code = secrets.token_urlsafe(32)
    _handoff[code] = (time.monotonic() + HANDOFF_TTL_SECONDS, payload)
    return code


def consume_handoff(code: str) -> Optional[dict[str, Any]]:
    """Ambil (sekali) payload handoff. ``None`` kalau sudah dipakai/expired."""
    _prune_handoff()
    item = _handoff.pop(code, None)
    if item is None:
        return None
    expires_at, payload = item
    if expires_at < time.monotonic():
        return None
    return payload


# ── OIDC HTTP ────────────────────────────────────────────────────────────
def build_authorize_url(cfg: SsoConfig, state: str, code_challenge: str) -> str:
    params = {
        "response_type": "code",
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "scope": cfg.scopes,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    sep = "&" if urlsplit(cfg.authorize_url).query else "?"
    return f"{cfg.authorize_url}{sep}{urlencode(params)}"


async def exchange_code(cfg: SsoConfig, code: str, code_verifier: str) -> str:
    """Tukar authorization code jadi access token di token endpoint."""
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": cfg.redirect_uri,
        "client_id": cfg.client_id,
        "code_verifier": code_verifier,
    }
    if cfg.client_secret:
        form["client_secret"] = cfg.client_secret

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                cfg.token_url, data=form, headers={"Accept": "application/json"}
            )
    except httpx.HTTPError as exc:
        raise SsoError("Tidak dapat menghubungi provider SSO.") from exc

    if resp.status_code >= 400:
        logger.warning("Token endpoint SSO menolak permintaan: %s", resp.text[:300])
        raise SsoError("Provider SSO menolak permintaan login.")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise SsoError("Respons token endpoint SSO tidak valid.") from exc

    token = payload.get("access_token")
    if not token:
        raise SsoError("Provider SSO tidak mengembalikan access token.")
    return str(token)


async def fetch_userinfo(cfg: SsoConfig, access_token: str) -> dict[str, Any]:
    """Ambil profil user dari userinfo endpoint."""
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                cfg.userinfo_url,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            )
    except httpx.HTTPError as exc:
        raise SsoError("Tidak dapat menghubungi provider SSO.") from exc

    if resp.status_code >= 400:
        logger.warning("Userinfo endpoint SSO menolak permintaan: %s", resp.text[:300])
        raise SsoError("Gagal mengambil profil user dari provider SSO.")

    try:
        data = resp.json()
    except ValueError as exc:
        raise SsoError("Respons userinfo SSO tidak valid.") from exc

    if not isinstance(data, dict):
        raise SsoError("Respons userinfo SSO tidak valid.")
    return data


def extract_identity(userinfo: dict[str, Any]) -> tuple[str, str, str]:
    """Ambil (email, nama, subject) dari userinfo.

    Email adalah identitas utama karena ``users_arsip.email`` unik dan
    tidak ada kolom terpisah untuk subject/provider — tidak boleh ada
    perubahan skema DB.
    """
    email = str(userinfo.get("email") or "").strip().lower()
    if not email:
        for key in ("preferred_username", "upn", "mail"):
            value = str(userinfo.get(key) or "").strip().lower()
            if "@" in value:
                email = value
                break
    if not email or "@" not in email:
        raise SsoError("Provider SSO tidak mengirim email yang valid.")

    if userinfo.get("email_verified") is False:
        raise SsoError("Email dari provider SSO belum terverifikasi.")

    name = str(
        userinfo.get("name")
        or userinfo.get("given_name")
        or userinfo.get("full_name")
        or ""
    ).strip()
    if not name:
        name = email.split("@")[0]

    subject = str(userinfo.get("sub") or "").strip()
    return email, name, subject


def domain_allowed(cfg: SsoConfig, email: str) -> bool:
    """True kalau email boleh masuk (dan boleh auto-register).

    ``allowed_domains`` kosong = semua domain diterima.
    """
    if not cfg.allowed_domains:
        return True
    domain = email.rsplit("@", 1)[-1].lower()
    return any(domain == d for d in cfg.allowed_domains)
