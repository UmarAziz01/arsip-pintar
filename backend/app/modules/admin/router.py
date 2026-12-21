"""Router admin untuk Arsip Pintar.

Semua endpoint di-mount di bawah ``/api/admin`` dan diproteksi
``Depends(require_admin)`` (lihat ``app/common/dependencies.py``).
Gate admin berbasis env ``ADMIN_EMAILS`` (bukan kolom DB) — sesuai
kendala: tidak ada perubahan tabel/DB.

Kategori endpoint:
  - Storage monitor (overview, per-user breakdown, status distribution)
  - User management (list, detail, set quota, reset usage, reset password)
  - API key admin (list all, generate bulk, deactivate)
  - Model files (status info + streaming upload + hot-reload classifier)
"""

from __future__ import annotations

import logging
import os
import secrets
import string
import uuid as _uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependencies import get_current_user, get_db, require_admin
from app.core.config import settings
from app.core.gdrive_config import (
    OVERRIDE_KEYS as GD_OVERRIDE_KEYS,
)
from app.core.gdrive_config import (
    config_path as gdrive_config_path,
)
from app.core.gdrive_config import (
    get_gdrive_config,
)
from app.core.gdrive_config import (
    read_overrides as gdrive_read_overrides,
)
from app.core.gdrive_config import (
    reset_gdrive_overrides,
)
from app.core.gdrive_config import (
    save_gdrive_overrides,
)
from app.core.security import (
    CurrentUser,
    generate_api_key,
    hash_password,
)
from app.core.sso import (
    OVERRIDE_KEYS,
    config_path as sso_config_path,
    get_sso_config,
    mask_secret,
    read_overrides as sso_read_overrides,
    reset_sso_overrides,
    save_sso_overrides,
)
from app.modules.admin import crud as admin_crud
from app.modules.admin.schemas import (
    ApiKeyAdminOut,
    ApiKeyBulkCreatedOut,
    GDriveConfigOut,
    GDriveConfigUpdateIn,
    ModelFileInfo,
    ModelStatusOut,
    PasswordResetOut,
    QuotaUpdateIn,
    SsoConfigOut,
    SsoConfigUpdateIn,
    StatusDistribution,
    StorageOverview,
    UserDetail,
    UserStorageRow,
    UserSummary,
)
from app.modules.dokumen import crud as repo

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/admin",
    tags=["Admin"],
    # require_admin sudah include get_current_user; tidak perlu double-stack.
    dependencies=[Depends(require_admin)],
)


# ── Helper ──────────────────────────────────────────────────────────────
def _to_user_summary(user) -> UserSummary:
    """Konversi ORM User → Pydantic UserSummary."""
    return UserSummary(
        id=str(user.id),
        nama=user.nama,
        email=user.email,
        is_active=user.is_active,
        kuota_penyimpanan_byte=int(user.kuota_penyimpanan_byte),
        penyimpanan_terpakai_byte=int(user.penyimpanan_terpakai_byte),
        created_at=user.created_at,
    )


# ── Storage monitor ─────────────────────────────────────────────────────
@router.get("/storage/overview", response_model=StorageOverview)
async def storage_overview_endpoint(
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Agregat total storage seluruh sistem (1 query, semua angka)."""
    return await admin_crud.storage_overview(db)


@router.get("/storage/users", response_model=list[UserStorageRow])
async def storage_users_endpoint(
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Per-user breakdown dengan progress bar pct = used_reported/quota."""
    return await admin_crud.user_storage_breakdown(db)


@router.get(
    "/storage/status-distribution",
    response_model=list[StatusDistribution],
)
async def storage_status_distribution_endpoint(
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Distribusi jumlah dokumen per status (TERKLASIFIKASI, PERLU_TINJAUAN, dll)."""
    return await admin_crud.document_status_distribution(db)


# ── User management ─────────────────────────────────────────────────────
@router.get("/users", response_model=list[UserSummary])
async def list_users_endpoint(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    users, _total = await admin_crud.list_users(db, skip=skip, limit=limit, search=search)
    return [_to_user_summary(u) for u in users]


@router.get("/users/{user_id}", response_model=UserDetail)
async def get_user_endpoint(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    try:
        uid = _uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(400, "user_id tidak valid")
    detail = await admin_crud.get_user_detail(db, uid)
    if not detail:
        raise HTTPException(404, "User tidak ditemukan")
    return detail


@router.patch("/users/{user_id}/quota", response_model=UserSummary)
async def update_quota_endpoint(
    user_id: str,
    payload: QuotaUpdateIn,
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    try:
        uid = _uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(400, "user_id tidak valid")
    ok = await admin_crud.update_user_quota(db, uid, payload.kuota_penyimpanan_byte)
    if not ok:
        raise HTTPException(404, "User tidak ditemukan")
    await db.commit()
    user = await repo.get_user_by_id(db, uid)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    return _to_user_summary(user)


@router.post("/users/{user_id}/reset-usage", response_model=UserSummary)
async def reset_usage_endpoint(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Set ``penyimpanan_terpakai_byte = 0``. Counter naik lagi dari sini
    untuk upload berikutnya. Drift vs live ter-resolve natural karena
    ``crud.create_dokumen_with_metadata`` selalu increment di tiap upload."""
    try:
        uid = _uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(400, "user_id tidak valid")
    ok = await admin_crud.reset_user_storage(db, uid)
    if not ok:
        raise HTTPException(404, "User tidak ditemukan")
    await db.commit()
    user = await repo.get_user_by_id(db, uid)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    return _to_user_summary(user)


def _generate_random_password(length: int = 16) -> str:
    """Password random URL-friendly, gampang diketik ulang."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


@router.post(
    "/users/{user_id}/reset-password",
    response_model=PasswordResetOut,
)
async def reset_password_endpoint(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Generate password random baru. Plain password dikembalikan SEKALI
    ke admin untuk disampaikan ke user — backend tidak menyimpan plain."""
    try:
        uid = _uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(400, "user_id tidak valid")
    user = await repo.get_user_by_id(db, uid)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    new_password = _generate_random_password()
    ok = await admin_crud.update_user_password(db, uid, hash_password(new_password))
    if not ok:
        raise HTTPException(500, "Gagal mengupdate password.")
    await db.commit()
    logger.info("Admin reset password untuk user_id=%s", uid)
    return PasswordResetOut(user_id=str(uid), new_password=new_password)


@router.patch("/users/{user_id}/active", response_model=UserSummary)
async def set_user_active_endpoint(
    user_id: str,
    is_active: bool,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Toggle ``is_active`` user. Nonaktif = user tidak bisa login, tapi
    data dokumen mereka tetap ada (untuk recovery / audit).

    Guard: admin TIDAK boleh menonaktifkan akunnya sendiri — kalau
    dilakukan, dia akan langsung kehilangan sesi & tidak bisa login lagi
    untuk membatalkan. Lihat pola serupa di Dashboard untuk blokir
    pengguna menghancurkan kredensialnya sendiri.
    """
    try:
        uid = _uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(400, "user_id tidak valid")
    # require_admin gate ada di router-level dependencies, jadi current
    # sudah pasti admin terautentikasi di sini.
    if str(uid) == current.user_id:
        raise HTTPException(
            status_code=400,
            detail="Anda tidak bisa menonaktifkan akun Anda sendiri. "
            "Minta admin lain untuk melakukan ini jika diperlukan.",
        )
    ok = await admin_crud.update_user_active(db, uid, is_active)
    if not ok:
        raise HTTPException(404, "User tidak ditemukan")
    await db.commit()
    user = await repo.get_user_by_id(db, uid)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    return _to_user_summary(user)


# ── API key admin ───────────────────────────────────────────────────────
@router.get("/api-keys", response_model=list[ApiKeyAdminOut])
async def list_all_api_keys_endpoint(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    uid = None
    if user_id:
        try:
            uid = _uuid.UUID(user_id)
        except ValueError:
            raise HTTPException(400, "user_id tidak valid")
    rows, _total = await admin_crud.list_api_keys_admin(
        db, skip=skip, limit=limit, search=search, user_id=uid
    )
    return rows


@router.post(
    "/api-keys/bulk",
    response_model=list[ApiKeyBulkCreatedOut],
)
async def create_api_keys_bulk_endpoint(
    payload: dict,  # {"user_ids": [...]} — pakai dict langsung biar ringan
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Generate 1 API key per user_id di payload. Plain key dikembalikan
    sekali per row — admin harus menyalin langsung ke user.

    Import ApiKeyBulkCreateIn di sini agar tidak circular (schemas ↔ router).
    """
    from app.modules.admin.schemas import ApiKeyBulkCreateIn

    parsed = ApiKeyBulkCreateIn.model_validate(payload)

    out: list[ApiKeyBulkCreatedOut] = []
    for raw_id in parsed.user_ids:
        try:
            uid = _uuid.UUID(raw_id)
        except ValueError:
            raise HTTPException(400, f"user_id tidak valid: {raw_id}")
        user = await repo.get_user_by_id(db, uid)
        if not user:
            raise HTTPException(404, f"User {raw_id} tidak ditemukan")
        if not user.is_active:
            raise HTTPException(400, f"User {user.email} tidak aktif")
        plain, _hash = generate_api_key()
        row = await repo.create_api_key(db, uid, plain)
        out.append(
            ApiKeyBulkCreatedOut(
                user_id=str(uid),
                user_email=user.email,
                id_api_key=row.id_api_key,
                plain_key=plain,
                created_at=row.created_at,
            )
        )
    await db.commit()
    return out


@router.post(
    "/users/{user_id}/api-keys",
    response_model=ApiKeyBulkCreatedOut,
)
async def create_api_key_for_user_endpoint(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Single-user variant: generate 1 API key untuk user tertentu."""
    try:
        uid = _uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(400, "user_id tidak valid")
    user = await repo.get_user_by_id(db, uid)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    if not user.is_active:
        raise HTTPException(400, "User tidak aktif")
    plain, _hash = generate_api_key()
    row = await repo.create_api_key(db, uid, plain)
    await db.commit()
    return ApiKeyBulkCreatedOut(
        user_id=str(uid),
        user_email=user.email,
        id_api_key=row.id_api_key,
        plain_key=plain,
        created_at=row.created_at,
    )


@router.delete("/api-keys/{key_id}", status_code=204)
async def deactivate_api_key_endpoint(
    key_id: int,
    db: AsyncSession = Depends(get_db),
    _admin: CurrentUser = Depends(require_admin),
):
    """Deactivate API key apapun (admin override — tanpa filter user)."""
    ok = await admin_crud.deactivate_api_key_admin(db, key_id)
    if not ok:
        raise HTTPException(404, "API key tidak ditemukan")
    await db.commit()


# ── Model files (streaming upload + hot-reload) ────────────────────────
def _models_dir() -> Path:
    """Resolve folder models (sama logika dengan ``classifier._resolve_model_path``)."""
    folder = Path(settings.MODELS_FOLDER)
    if not folder.is_absolute():
        backend_root = Path(__file__).resolve().parent.parent.parent.parent
        folder = (backend_root / settings.MODELS_FOLDER).resolve()
    return folder


def _file_info(path: Path) -> ModelFileInfo:
    if not path.exists():
        return ModelFileInfo(filename=path.name, exists=False, size_bytes=0, mtime=None)
    stat = path.stat()
    return ModelFileInfo(
        filename=path.name,
        exists=True,
        size_bytes=int(stat.st_size),
        mtime=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
    )


@router.get("/models/status", response_model=ModelStatusOut)
async def model_status_endpoint(
    _admin: CurrentUser = Depends(require_admin),
):
    from app.core import classifier as _clf

    folder = _models_dir()
    onnx = folder / settings.CLASSIFIER_MODEL_FILE
    onnx_data = folder / f"{settings.CLASSIFIER_MODEL_FILE}.data"
    return ModelStatusOut(
        files=[_file_info(onnx), _file_info(onnx_data)],
        session_loaded=_clf._session is not None,
    )


@router.post("/models/onnx")
async def upload_model_endpoint(
    onnx: Optional[UploadFile] = File(None),
    onnx_data: Optional[UploadFile] = File(None),
    _admin: CurrentUser = Depends(require_admin),
):
    """Upload file ``model.onnx`` dan/atau ``model.onnx.data``.

    Streaming: baca chunk 8 MB per iterasi, tulis ke ``*.tmp`` dulu,
    lalu ``os.replace`` atomic swap. Kalau satu file gagal, semua
    di-cleanup. Setelah sukses, classifier di-reset supaya request
    berikutnya reload model baru dari disk.

    Tidak menyentuh tabel DB — file model disimpan di filesystem.
    """
    if not onnx and not onnx_data:
        raise HTTPException(
            status_code=400,
            detail="Setidaknya satu file (onnx atau onnx_data) harus diupload.",
        )

    uploads: list[tuple[str, UploadFile]] = []
    if onnx is not None:
        fname = onnx.filename or ""
        if not fname.endswith(".onnx") or fname.endswith(".onnx.data"):
            raise HTTPException(400, "Field 'onnx' harus file .onnx (bukan .data).")
        uploads.append((settings.CLASSIFIER_MODEL_FILE, onnx))
    if onnx_data is not None:
        fname = onnx_data.filename or ""
        if not fname.endswith(".onnx.data"):
            raise HTTPException(400, "Field 'onnx_data' harus file .onnx.data.")
        uploads.append((f"{settings.CLASSIFIER_MODEL_FILE}.data", onnx_data))

    folder = _models_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise HTTPException(500, f"Gagal membuat folder models: {exc}")

    results: dict[str, dict] = {}
    for target_name, upload in uploads:
        target_path = folder / target_name
        tmp_path = folder / f"{target_name}.tmp"
        written = 0
        try:
            with open(tmp_path, "wb") as f:
                while True:
                    chunk = await upload.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
                    if written > settings.MAX_MODEL_FILE_BYTES:
                        f.close()
                        tmp_path.unlink(missing_ok=True)
                        raise HTTPException(
                            413,
                            f"File {target_name} melebihi batas "
                            f"{settings.MAX_MODEL_FILE_BYTES // (1024 * 1024)} MB.",
                        )
            if written == 0:
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(400, f"File {target_name} kosong.")
            os.replace(tmp_path, target_path)
            results[target_name] = {"ok": True, "size_bytes": written}
            logger.info(
                "Admin upload model %s: %d bytes (atomic swap OK).",
                target_name,
                written,
            )
        except HTTPException:
            tmp_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.exception("Gagal upload model %s", target_name)
            raise HTTPException(500, f"Gagal menulis {target_name}: {exc}")

    from app.core import classifier as _clf
    _clf.reset_session()

    return {"ok": True, "files": results}


# ── SSO / OIDC ─────────────────────────────────────────────────────────
def _sso_config_payload() -> SsoConfigOut:
    """Konfigurasi SSO efektif + daftar field yang di-override file JSON."""
    cfg = get_sso_config()
    overrides = sso_read_overrides()
    return SsoConfigOut(
        enabled=cfg.enabled,
        ready=cfg.is_ready,
        client_id=cfg.client_id,
        client_secret_set=bool(cfg.client_secret),
        client_secret_masked=mask_secret(cfg.client_secret),
        authorize_url=cfg.authorize_url,
        token_url=cfg.token_url,
        userinfo_url=cfg.userinfo_url,
        redirect_uri=cfg.redirect_uri,
        scopes=cfg.scopes,
        allowed_domains=list(cfg.allowed_domains),
        button_label=cfg.button_label,
        auto_register=cfg.auto_register,
        overridden_fields=sorted(overrides.keys()),
        config_file=str(sso_config_path()),
        has_file_override=bool(overrides),
    )


@router.get("/sso/config", response_model=SsoConfigOut)
async def get_sso_config_endpoint(
    _admin: CurrentUser = Depends(require_admin),
):
    """Konfigurasi SSO efektif (env + override file JSON)."""
    return _sso_config_payload()


@router.patch("/sso/config", response_model=SsoConfigOut)
async def update_sso_config_endpoint(
    payload: SsoConfigUpdateIn,
    _admin: CurrentUser = Depends(require_admin),
):
    """Ubah konfigurasi SSO — disimpan sebagai override di file JSON.

    Nilai env tidak diubah; file JSON yang dipakai sebagai lapisan override.
    Field yang tidak dikirim tidak berubah.
    """
    patch = payload.model_dump(exclude_unset=True)
    if not patch:
        return _sso_config_payload()

    # ``client_secret`` tidak pernah dikembalikan apa adanya (hanya masked),
    # jadi string kosong berarti admin sengaja menghapus secret.
    overrides = dict(sso_read_overrides())
    for key, value in patch.items():
        if key not in OVERRIDE_KEYS:
            continue
        if value is None:
            continue
        if key == "allowed_domains" and isinstance(value, list):
            value = [str(v).strip().lower().lstrip("@") for v in value if str(v).strip()]
        overrides[key] = value

    try:
        save_sso_overrides(overrides)
    except OSError as exc:
        logger.exception("Gagal menulis konfigurasi SSO")
        raise HTTPException(500, f"Gagal menyimpan konfigurasi SSO: {exc}")

    logger.info("Admin memperbarui konfigurasi SSO (field: %s).", ", ".join(sorted(patch)))
    return _sso_config_payload()


@router.delete("/sso/config", response_model=SsoConfigOut)
async def reset_sso_config_endpoint(
    _admin: CurrentUser = Depends(require_admin),
):
    """Hapus override file — konfigurasi kembali ke nilai environment variable."""
    reset_sso_overrides()
    logger.info("Admin mereset konfigurasi SSO ke nilai env.")
    return _sso_config_payload()


# ── Google Drive ───────────────────────────────────────────────────────
def _gdrive_config_payload() -> GDriveConfigOut:
    """Konfigurasi Google Drive efektif + daftar field yang di-override file JSON."""
    cfg = get_gdrive_config()
    overrides = gdrive_read_overrides()
    return GDriveConfigOut(
        enabled=cfg.enabled,
        ready=cfg.is_ready,
        api_key_set=cfg.api_key_present,
        api_key_masked=mask_secret(cfg.api_key),
        client_id=cfg.client_id,
        client_secret_set=bool(cfg.client_secret),
        client_secret_masked=mask_secret(cfg.client_secret),
        redirect_uri=cfg.redirect_uri,
        scopes=cfg.scopes,
        root_folder=cfg.root_folder,
        mirror_enabled=cfg.mirror_enabled,
        overridden_fields=sorted(overrides.keys()),
        config_file=str(gdrive_config_path()),
        has_file_override=bool(overrides),
    )


@router.get("/gdrive/config", response_model=GDriveConfigOut)
async def get_gdrive_config_endpoint(
    _admin: CurrentUser = Depends(require_admin),
):
    """Konfigurasi Google Drive efektif (env + override file JSON)."""
    return _gdrive_config_payload()


@router.patch("/gdrive/config", response_model=GDriveConfigOut)
async def update_gdrive_config_endpoint(
    payload: GDriveConfigUpdateIn,
    _admin: CurrentUser = Depends(require_admin),
):
    """Ubah konfigurasi Google Drive — disimpan sebagai override di file JSON.

    Nilai env tidak diubah; file JSON yang dipakai sebagai lapisan override.
    Field yang tidak dikirim tidak berubah.
    """
    patch = payload.model_dump(exclude_unset=True)
    if not patch:
        return _gdrive_config_payload()

    # ``client_secret`` tidak pernah dikembalikan apa adanya (hanya masked),
    # jadi string kosong berarti admin sengaja menghapus secret.
    overrides = dict(gdrive_read_overrides())
    for key, value in patch.items():
        if key not in GD_OVERRIDE_KEYS:
            continue
        if value is None:
            continue
        overrides[key] = value

    try:
        save_gdrive_overrides(overrides)
    except OSError as exc:
        logger.exception("Gagal menulis konfigurasi Google Drive")
        raise HTTPException(500, f"Gagal menyimpan konfigurasi Google Drive: {exc}")

    logger.info(
        "Admin memperbarui konfigurasi Google Drive (field: %s).", ", ".join(sorted(patch))
    )
    return _gdrive_config_payload()


@router.delete("/gdrive/config", response_model=GDriveConfigOut)
async def reset_gdrive_config_endpoint(
    _admin: CurrentUser = Depends(require_admin),
):
    """Hapus override file — konfigurasi kembali ke nilai environment variable."""
    reset_gdrive_overrides()
    logger.info("Admin mereset konfigurasi Google Drive ke nilai env.")
    return _gdrive_config_payload()
