"""Router utama PRD Modul 1-5.

Endpoint yang di-implement:
- POST  /api/auth/register          F-AUTH-01
- POST  /api/auth/login             F-AUTH-02
- POST  /api/auth/refresh
- POST  /api/auth/api-keys          F-AUTH-03 (generate)
- GET   /api/auth/api-keys          list milik user
- DELETE /api/auth/api-keys/{id}    revoke

- POST  /api/dokumen/upload             F-UPL-01 (web)
- POST  /api/dokumen/extension-upload   F-UPL-02 (ekstensi, silent ignore)
- GET   /api/dokumen                    F-DOC-01 + F-DOC-02 (filter)
- GET   /api/dokumen/{id}               F-DOC-03 (presigned download URL)
- GET   /api/dokumen/{id}/raw           F-DOC-03 (stream lewat API)
- PATCH /api/dokumen/{id}               F-DOC-04 (edit metadata)
- DELETE /api/dokumen/{id}              F-DOC-05 (hapus + MinIO cleanup)

- GET   /api/dokumen/search/by-name     F-SRC-02
- GET   /api/dokumen/search/by-metadata F-SRC-03
- GET   /api/dokumen/search/fulltext    F-SRC-04

- GET   /api/dashboard/categories       F-DSH-01
- GET   /api/dashboard/storage          F-DSH-02

- GET   /api/labels                     list label PRD
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import logging
import time
import uuid
import jwt
from typing import List, Optional

from fastapi import (
    Body,
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import select

from app.modules.dokumen.utils import generate_nama_file_sistem
from app.common.dependencies import CurrentUser, get_current_user, get_db, require_web_user
from app.core.archive_engine import (
    get_rejection_message,
    is_supported_file,
    process_upload,
    upload_to_minio,
)
from app.core.config import settings
from app.core import status as status_mod
from app.core.minio import (
    MinioUnavailable,
    delete_object as minio_delete_object,
    presigned_get_url,
    stream_object,
)
from app.modules.gdrive.service import move_document as gdrive_move_document
from app.modules.gdrive.service import schedule_mirror as schedule_drive_mirror
from app.modules.gdrive.service import trash_document as gdrive_trash_document
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    generate_api_key,
    hash_password,
    verify_password,
)
from app.modules.dokumen import crud as repo
from app.modules.dokumen import models as m
from app.modules.dokumen.schemas import (
    CategoryStat,
    DokumenListResponse,
    DokumenOut,
    DokumenUpdate,
    DokumenUploadResponse,
    ExtensionUploadResponse,
    LabelOut,
    SearchResult,
    StorageStat,
    TagOut,
    SendOtpIn,
    VerifyOtpIn,
    ResetPasswordIn,
)
from app.core.email import send_email_otp, send_email_change_magic_link  # sesuaikan dengan helper email Anda
from app.core.security import generate_otp, hash_password

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Helpers ───────────────────────────────────────────────────────────────
async def _dokumen_to_pydantic(db: AsyncSession, doc_id: uuid.UUID) -> DokumenOut:
    """Re-fetch dokumen dengan relasi eager-loaded, lalu konversi ke Pydantic.

    Hindari `MissingGreenlet`: akses `doc.label`, `doc.tag_links`, `doc.ocr_metadata`
    di async context tanpa selectinload akan memicu lazy load sinkron → error.
    """
    res = await db.execute(
        select(m.Dokumen)
        .options(
            selectinload(m.Dokumen.label),
            selectinload(m.Dokumen.tag_links).selectinload(m.DokumenTag.tag),
            selectinload(m.Dokumen.ocr_metadata).selectinload(m.MetadataOcrAi.label_prediksi),
        )
        .where(m.Dokumen.id == doc_id)
    )
    fresh = res.scalar_one_or_none()
    if fresh is None:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    return _to_dokumen_out(fresh)


def _to_dokumen_out(doc: m.Dokumen) -> DokumenOut:
    """Konversi ORM → Pydantic. Pemanggil WAJIB sudah pre-load relasi
    `label`, `tag_links.tag`, dan `ocr_metadata` (+ `ocr_metadata.label_prediksi`)
    via selectinload / db.refresh(..., attribute_names=...)."""
    return DokumenOut(
        id=doc.id,
        id_user=doc.id_user,
        id_label_final=doc.id_label_final,
        nama_file_asli=doc.nama_file_asli,
        nama_file_sistem=doc.nama_file_sistem,
        path_minio=doc.path_minio,
        tipe_file=doc.tipe_file,
        ukuran_byte=doc.ukuran_byte,
        status=doc.status,
        sumber_upload=doc.sumber_upload,
        waktu_upload=doc.waktu_upload,
        is_deleted=doc.is_deleted,
        waktu_hapus=doc.waktu_hapus,
        label_nama=doc.label.nama_label if doc.label else None,
        label_prediksi_nama=(
            doc.ocr_metadata.label_prediksi.nama_label
            if (doc.ocr_metadata and doc.ocr_metadata.label_prediksi)
            else None
        ),
        tags=[link.tag.nama_tag for link in (doc.tag_links or []) if link.tag],
        ocr_akurasi=doc.ocr_metadata.hasil_akurasi if doc.ocr_metadata else None,
    )

def create_email_change_token(user_id: str, new_email: str, jti: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    payload = {
        "sub": user_id,
        "new_email": new_email.lower(),
        "jti": jti,
        "purpose": "email_change",
        "exp": expire,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)

# ═══════════════════════════════════════════════════════════════════════════
# AUTH
# ═══════════════════════════════════════════════════════════════════════════
from pydantic import BaseModel, EmailStr, Field as PField



class MeOut(BaseModel):
    id: str
    nama: str
    email: str
    semester: str | None = None
    is_active: bool
    created_at: str
    kuota_penyimpanan_byte: int
    penyimpanan_terpakai_byte: int

class VerifyEmailChangeIn(BaseModel):
    token: str

class ProfileUpdateOut(MeOut):
    email_verification_sent: bool = False
    pending_email: Optional[str] = None


class RegisterIn(BaseModel):
    nama: str = PField(min_length=2, max_length=150)
    email: EmailStr
    password: str = PField(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshIn(BaseModel):
    refresh_token: str


class ApiKeyOut(BaseModel):
    id_api_key: int
    plain_key: str  # hanya dikembalikan SEKALI saat generate
    created_at: str

@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterIn, db: AsyncSession = Depends(get_db)):
    existing = await repo.get_user_by_email(db, payload.email)
    if existing:
        raise HTTPException(409, "Email sudah terdaftar")
    user = await repo.create_user(
        db,
        nama=payload.nama,
        email=payload.email,
        password_hash=hash_password(payload.password),
        kuota_byte=settings.DEFAULT_STORAGE_QUOTA_BYTES,
    )
    user.is_active = False
    await repo.ensure_default_labels(db)

    otp = generate_otp(6)
    await repo.create_email_verification(db, payload.email, otp, expires_minutes=10)
    await db.commit()

    try:
        await send_email_otp(payload.email, otp, purpose="Aktivasi Akun")
    except Exception:
        logger.exception("Gagal kirim email OTP pendaftaran ke %s", payload.email)

    return {
        "id": str(user.id),
        "email": user.email,
        "message": "Registrasi berhasil. Silakan cek email untuk kode OTP aktivasi.",
    }


@router.post("/auth/login", response_model=TokenOut)
async def login(payload: LoginIn, db: AsyncSession = Depends(get_db)):
    user = await repo.get_user_by_email(db, payload.email)
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Email atau password salah")
    if not user.is_active:
        raise HTTPException(403, "Akun tidak aktif")
    return TokenOut(
        access_token=create_access_token(str(user.id), user.email),
        refresh_token=create_refresh_token(str(user.id), user.email),
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRES_MIN * 60,
    )


@router.post("/auth/refresh", response_model=TokenOut)
async def refresh(payload: RefreshIn, db: AsyncSession = Depends(get_db)):
    try:
        data = decode_refresh_token(payload.refresh_token)
    except ValueError as exc:
        raise HTTPException(401, f"Refresh token invalid: {exc}")
    user_id = data["sub"]
    user = await repo.get_user_by_id(db, uuid.UUID(user_id))
    if not user or not user.is_active:
        raise HTTPException(401, "User tidak aktif")
    return TokenOut(
        access_token=create_access_token(str(user.id), user.email),
        refresh_token=create_refresh_token(str(user.id), user.email),
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRES_MIN * 60,
    )


@router.get("/auth/me", response_model=MeOut)
async def auth_me(
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Kembalikan profil user aktif. Dipakai FE ProtectedRoute."""
    user = await repo.get_user_by_id(db, uuid.UUID(current.user_id))
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    return MeOut(
        id=str(user.id),
        nama=user.nama,
        email=user.email,
        semester=user.semester,
        is_active=user.is_active,
        created_at=user.created_at.isoformat(),
        kuota_penyimpanan_byte=user.kuota_penyimpanan_byte,
        penyimpanan_terpakai_byte=user.penyimpanan_terpakai_byte,
    )


class ProfileUpdateIn(BaseModel):
    nama: Optional[str] = PField(default=None, min_length=2, max_length=150)
    email: Optional[EmailStr] = None
    semester: Optional[str] = PField(default=None, max_length=20)


class ChangePasswordIn(BaseModel):
    current_password: str = PField(min_length=1, max_length=128)
    new_password: str = PField(min_length=8, max_length=128)


@router.patch("/auth/me", response_model=ProfileUpdateOut)
async def update_me(
    payload: ProfileUpdateIn,
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    user_uuid = uuid.UUID(current.user_id)
    email_verification_sent = False
    pending_email = None

    # 1. Jika ada perubahan email -> JANGAN langsung update DB, kirim Magic Link
    if payload.email and payload.email.lower() != current.email.lower():
        new_email_clean = payload.email.lower().strip()
        existing = await repo.get_user_by_email(db, new_email_clean)
        if existing and str(existing.id) != current.user_id:
            raise HTTPException(409, "Email sudah digunakan akun lain")

        # Simpan jti ke tabel EmailVerification agar link hanya bisa dipakai 1x
        jti = uuid.uuid4().hex
        await repo.create_email_verification(db, new_email_clean, jti, expires_minutes=15)
        
        token = create_email_change_token(current.user_id, new_email_clean, jti)
        # Pastikan settings.FRONTEND_URL sudah ada di config.py (misal: "https://arsippintar.sinflab.my.id")
        magic_link = f"{settings.FRONTEND_URL}/verify-email-change?token={token}"

        try:
            await send_email_change_magic_link(new_email_clean, magic_link)
            email_verification_sent = True
            pending_email = new_email_clean
        except Exception:
            logger.exception("Gagal kirim magic link ubah email ke %s", new_email_clean)
            raise HTTPException(500, "Gagal mengirimkan email verifikasi ke alamat baru")

    # 2. Update nama & semester langsung (tanpa email)
    user = await repo.update_user_profile(
        db,
        user_uuid,
        nama=payload.nama,
        email=None,  # Email baru menunggu verifikasi magic link
        semester=payload.semester,
    )
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    await db.commit()

    return ProfileUpdateOut(
        id=str(user.id),
        nama=user.nama,
        email=user.email,
        semester=user.semester,
        is_active=user.is_active,
        created_at=user.created_at.isoformat(),
        kuota_penyimpanan_byte=user.kuota_penyimpanan_byte,
        penyimpanan_terpakai_byte=user.penyimpanan_terpakai_byte,
        email_verification_sent=email_verification_sent,
        pending_email=pending_email,
    )

@router.post("/auth/verify-email-change")
async def verify_email_change(
    payload: VerifyEmailChangeIn,
    db: AsyncSession = Depends(get_db),
):
    """Konfirmasi perubahan email dari Magic Link."""
    try:
        data = jwt.decode(
            payload.token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(400, "Tautan verifikasi sudah kedaluwarsa. Silakan ajukan ulang di halaman Profil.")
    except jwt.InvalidTokenError:
        raise HTTPException(400, "Tautan verifikasi tidak valid.")

    if data.get("purpose") != "email_change":
        raise HTTPException(400, "Token tidak valid untuk perubahan email.")

    user_id = data.get("sub")
    new_email = data.get("new_email")
    jti = data.get("jti")

    # Cek validitas one-time token di tabel EmailVerification
    is_valid_once = await repo.verify_otp(db, new_email, jti)
    if not is_valid_once:
        raise HTTPException(400, "Tautan verifikasi sudah pernah digunakan atau kedaluwarsa.")

    # Cek ulang apakah email baru sudah diambil user lain saat jeda verifikasi
    existing = await repo.get_user_by_email(db, new_email)
    if existing and str(existing.id) != user_id:
        raise HTTPException(409, "Email ini baru saja digunakan oleh akun lain.")

    user = await repo.update_user_profile(
        db,
        uuid.UUID(user_id),
        email=new_email,
    )
    if not user:
        raise HTTPException(404, "Akun pengguna tidak ditemukan.")

    await db.commit()
    return {
        "message": "Alamat email berhasil diperbarui.",
        "email": user.email,
    }

@router.post("/auth/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: ChangePasswordIn,
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    """Ganti password user aktif. Wajib kirim password lama untuk
    verifikasi. Setelah berhasil, token JWT yang ada tetap valid sampai
    expire (tidak di-invalidate paksa)."""
    user = await repo.get_user_by_id(db, uuid.UUID(current.user_id))
    if not user:
        raise HTTPException(404, "User tidak ditemukan")

    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(401, "Password lama salah")

    if payload.current_password == payload.new_password:
        raise HTTPException(
            400,
            "Password baru tidak boleh sama dengan password lama",
        )

    ok = await repo.update_user_password(
        db,
        user.id,
        hash_password(payload.new_password),
    )
    if not ok:
        raise HTTPException(500, "Gagal memperbarui password")
    await db.commit()
    return None


@router.post("/auth/api-keys", response_model=ApiKeyOut)
async def create_api_key(
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    """F-AUTH-03: hasil API key hanya dikembalikan SEKALI di response ini."""
    plain, _ = generate_api_key()
    row = await repo.create_api_key(db, uuid.UUID(current.user_id), plain)
    await db.commit()
    return ApiKeyOut(
        id_api_key=row.id_api_key,
        plain_key=plain,
        created_at=row.created_at.isoformat(),
    )


@router.get("/auth/api-keys")
async def list_api_keys(
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await repo.list_api_keys(db, uuid.UUID(current.user_id))
    return [
        {
            "id_api_key": r.id_api_key,
            "created_at": r.created_at.isoformat(),
            "is_active": r.is_active,
            "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
        }
        for r in rows
    ]


@router.delete("/auth/api-keys/{key_id}", status_code=204)
async def revoke_api_key(
    key_id: int,
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    ok = await repo.deactivate_api_key(db, uuid.UUID(current.user_id), key_id)
    if not ok:
        raise HTTPException(404, "API key tidak ditemukan")
    await db.commit()


# ═══════════════════════════════════════════════════════════════════════════
# LABELS & TAGS
# ═══════════════════════════════════════════════════════════════════════════
@router.get("/labels", response_model=List[LabelOut])
async def get_labels(db: AsyncSession = Depends(get_db)):
    return await repo.list_labels(db)


@router.get("/tags", response_model=List[TagOut])
async def get_tags(
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    return await repo.list_user_tags(db, uuid.UUID(current.user_id))


# ═══════════════════════════════════════════════════════════════════════════
# UPLOAD — RAM-First Engine
# ═══════════════════════════════════════════════════════════════════════════
@router.post(
    "/dokumen/upload",
    response_model=DokumenUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_web(
    file: UploadFile = File(...),
    tags: Optional[str] = Form(None, description="Tag dipisah koma"),
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-UPL-01: upload dari web form. Return 201 jika disimpan, HTTP error jika ditolak."""
    filename = file.filename or "file"

    # 1. Validasi format file di awal sebelum membaca seluruh byte ke RAM
    if not is_supported_file(file.content_type, filename):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=get_rejection_message("unsupported_type"),
        )

    payload = await file.read()

    # 2. Validasi ukuran file
    if len(payload) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=get_rejection_message("empty"),
        )
    if len(payload) > settings.MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=get_rejection_message("oversize"),
        )

    # 3. Validasi sisa kuota user
    user_uuid = uuid.UUID(current.user_id)
    user = await repo.get_user_by_id(db, user_uuid)
    if user and user.penyimpanan_terpakai_byte + len(payload) > user.kuota_penyimpanan_byte:
        used_mb = user.penyimpanan_terpakai_byte / (1024 * 1024)
        quota_mb = user.kuota_penyimpanan_byte / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"{get_rejection_message('quota_exceeded')} ({used_mb:.1f} MB / {quota_mb:.1f} MB terpakai).",
        )

    await repo.ensure_default_labels(db)

    # 4. Proses OCR + Klasifikasi AI + Kompresi di RAM
    result = await process_upload(
        payload=payload,
        file_name=filename,
        content_type=file.content_type,
        user_id=user_uuid,
    )
    if not result.stored:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=get_rejection_message(result.rejection_reason),
        )

    # 5. Upload ke MinIO
    try:
        await upload_to_minio(result, user_uuid)
    except MinioUnavailable:
        logger.exception("MinIO upload gagal")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=get_rejection_message("storage_unavailable"),
        )

    # 6. Keputusan TERKLASIFIKASI vs PERLU_TINJAUAN berdasar threshold
    threshold = settings.CLASSIFIER_CONFIDENCE_THRESHOLD
    if result.confidence >= threshold:
        final_status = status_mod.TERKLASIFIKASI
        final_label_name = result.label
    else:
        final_status = status_mod.PERLU_TINJAUAN
        final_label_name = None

    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
    doc = await repo.create_dokumen_with_metadata(
        db,
        user_id=user_uuid,
        label_name=final_label_name,
        label_prediksi_name=result.label,
        nama_file_asli=filename,
        nama_file_sistem=filename,
        path_minio=result.object_key,
        tipe_file=result.content_type,
        ukuran_byte=result.compressed_size,
        sumber_upload="WEB",
        ocr_text=result.ocr_text,
        confidence=result.confidence,
        status=final_status,
        tag_names=tag_list,
    )

    kategori_penamaan = final_label_name if final_label_name else result.label
    semester_user = str(user.semester) if hasattr(user, "semester") and user.semester else "n"

    doc.nama_file_sistem = generate_nama_file_sistem(
        waktu=datetime.now(timezone.utc),
        kategori=kategori_penamaan,
        nama_file_asli=filename,
        semester=semester_user,
    )
    await db.commit()

    # Mirror ke Google Drive user (best-effort, di background).
    schedule_drive_mirror(
        user_id=user_uuid,
        object_key=result.object_key,
        file_name=doc.nama_file_sistem or filename,
        label=result.label,
        data=result.compressed_bytes or b"",
        content_type=result.content_type,
        id_dokumen=doc.id,
    )

    return DokumenUploadResponse(
        dokumen=await _dokumen_to_pydantic(db, doc.id),
        compressed_size=result.compressed_size,
        original_size=result.original_size,
        confidence=result.confidence,
        label=result.label,
        status=final_status,
    )


@router.post("/dokumen/extension-upload", response_model=ExtensionUploadResponse)
async def upload_extension(
    file: UploadFile = File(...),
    tags: Optional[str] = Form(None),
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-UPL-02: dipanggil ekstensi browser. Silent ignore = HTTP 200 dengan
    ``accepted=False`` dan pesan ``reason`` yang seragam dengan versi Web."""
    t_total_start = time.perf_counter()
    filename = file.filename or "file"
    mime = (file.content_type or "").split(";")[0].strip().lower()
    user_uuid = uuid.UUID(current.user_id)

    # ── Stage 0: file type guard (sebelum baca ke RAM)
    if not is_supported_file(file.content_type, filename):
        logger.info(
            "[EXT] reject: unsupported_type  user=%s  filename=%s  mime=%s",
            current.user_id[:8], filename, mime or "?",
        )
        return ExtensionUploadResponse(
            accepted=False,
            reason=get_rejection_message("unsupported_type"),
        )

    payload = await file.read()
    size_bytes = len(payload)

    logger.info(
        "[EXT] in  user=%s  filename=%s  mime=%s  size_bytes=%d",
        current.user_id[:8], filename, mime or "?", size_bytes,
    )

    # ── Stage 1: size guard (dipisah antara empty dan oversize)
    if size_bytes == 0:
        logger.info("[EXT] reject: empty  user=%s  filename=%s", current.user_id[:8], filename)
        return ExtensionUploadResponse(
            accepted=False,
            reason=get_rejection_message("empty"),
        )
    if size_bytes > settings.MAX_FILE_SIZE_BYTES:
        logger.info(
            "[EXT] reject: oversize  size_kb=%.1f  max_mb=%d",
            size_bytes / 1024,
            settings.MAX_FILE_SIZE_BYTES // (1024 * 1024),
        )
        return ExtensionUploadResponse(
            accepted=False,
            reason=get_rejection_message("oversize"),
        )

    # ── Stage 2: quota check
    user = await repo.get_user_by_id(db, user_uuid)
    if user and user.penyimpanan_terpakai_byte + size_bytes > user.kuota_penyimpanan_byte:
        used_mb = user.penyimpanan_terpakai_byte / (1024 * 1024)
        quota_mb = user.kuota_penyimpanan_byte / (1024 * 1024)
        logger.info(
            "[EXT] reject: quota_exceeded  used=%.1f MB  quota=%.1f MB  add=%.1f MB",
            used_mb, quota_mb, size_bytes / (1024 * 1024),
        )
        return ExtensionUploadResponse(
            accepted=False,
            reason=f"{get_rejection_message('quota_exceeded')} ({used_mb:.1f} MB / {quota_mb:.1f} MB terpakai).",
        )
    if user:
        logger.info(
            "[EXT] quota ok  used=%.1f MB  quota=%.1f MB  after=%.1f MB",
            user.penyimpanan_terpakai_byte / (1024 * 1024),
            user.kuota_penyimpanan_byte / (1024 * 1024),
            (user.penyimpanan_terpakai_byte + size_bytes) / (1024 * 1024),
        )

    await repo.ensure_default_labels(db)

    # ── Stage 3: engine (OCR + classification + compression di dalam process_upload)
    t_engine_start = time.perf_counter()
    logger.info("[EXT] engine: start (OCR + IndoBERT + compression)")
    result = await process_upload(
        payload=payload,
        file_name=filename,
        content_type=file.content_type,
        user_id=user_uuid,
    )
    t_engine = time.perf_counter() - t_engine_start
    logger.info(
        "[EXT] engine: done in %.2fs  stored=%s  reason=%s  "
        "label=%s  conf=%.2f  ocr_len=%d  original=%d  compressed=%d  ratio=%.1f%%",
        t_engine,
        result.stored,
        result.rejection_reason or "-",
        result.label,
        result.confidence,
        len(result.ocr_text),
        result.original_size,
        result.compressed_size,
        100.0 * (1 - result.compressed_size / result.original_size)
        if result.original_size else 0.0,
    )
    if not result.stored:
        return ExtensionUploadResponse(
            accepted=False,
            reason=get_rejection_message(result.rejection_reason),
        )

    # ── Stage 4: MinIO upload (compressed bytes)
    t_minio_start = time.perf_counter()
    try:
        await upload_to_minio(result, user_uuid)
    except MinioUnavailable:
        logger.exception("[EXT] minio FAILED after %.2fs", time.perf_counter() - t_minio_start)
        return ExtensionUploadResponse(
            accepted=False,
            reason=get_rejection_message("storage_unavailable"),
        )
    t_minio = time.perf_counter() - t_minio_start
    logger.info(
        "[EXT] minio  upload=%.2fs   key=%s   size=%d bytes",
        t_minio, result.object_key, result.compressed_size,
    )

    # ── Stage 5: status decision + DB insert
    threshold = settings.CLASSIFIER_CONFIDENCE_THRESHOLD
    if result.confidence >= threshold:
        final_status = status_mod.TERKLASIFIKASI
        final_label_name = result.label
    else:
        final_status = status_mod.PERLU_TINJAUAN
        final_label_name = None

    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
    t_db_start = time.perf_counter()
    doc = await repo.create_dokumen_with_metadata(
        db,
        user_id=user_uuid,
        label_name=final_label_name,
        label_prediksi_name=result.label,
        nama_file_asli=filename,
        nama_file_sistem=filename,
        path_minio=result.object_key,
        tipe_file=result.content_type,
        ukuran_byte=result.compressed_size,
        sumber_upload="EXTENSION",
        ocr_text=result.ocr_text,
        confidence=result.confidence,
        status=final_status,
        tag_names=tag_list,
    )
    semester_user = str(user.semester) if hasattr(user, "semester") and user.semester else "n"

    kategori_penamaan = final_label_name if final_label_name else result.label
    doc.nama_file_sistem = generate_nama_file_sistem(
        waktu=datetime.now(timezone.utc),
        kategori=kategori_penamaan,
        nama_file_asli=filename,
        semester=semester_user,
    )

    await db.commit()
    t_db = time.perf_counter() - t_db_start

    # Mirror ke Google Drive user (best-effort, di background).
    schedule_drive_mirror(
        user_id=user_uuid,
        object_key=result.object_key,
        file_name=doc.nama_file_sistem or filename,
        label=result.label,
        data=result.compressed_bytes or b"",
        content_type=result.content_type,
        id_dokumen=doc.id,
    )

    doc_pydantic = await _dokumen_to_pydantic(db, doc.id)
    total_elapsed = time.perf_counter() - t_total_start
    logger.info(
        "[EXT] db     insert=%.2fs   doc_id=%s   status=%s   label=%s",
        t_db, str(doc.id), final_status,
        doc_pydantic.label_nama or "(perlu tinjauan)",
    )
    compression_ratio = (
        100.0 * (1 - result.compressed_size / result.original_size)
        if result.original_size else 0.0
    )
    logger.info(
        "[EXT] done   total=%.2fs  engine=%.2fs  minio=%.2fs  db=%.2fs  "
        "status=%s  label=%s  conf=%.2f  size=%d→%d (↓%.1f%%)",
        total_elapsed, t_engine, t_minio, t_db,
        final_status,
        doc_pydantic.label_nama or "(perlu tinjauan)",
        result.confidence,
        result.original_size,
        result.compressed_size,
        compression_ratio,
    )

    return ExtensionUploadResponse(accepted=True, dokumen=doc_pydantic)

# ═══════════════════════════════════════════════════════════════════════════
# CRUD DOKUMEN
# ═══════════════════════════════════════════════════════════════════════════
@router.get("/dokumen", response_model=DokumenListResponse)
async def list_dokumen(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    label_id: Optional[int] = Query(None, description="Filter F-DOC-02 by label"),
    include_review: bool = Query(
        False,
        description="Jika true, sertakan dokumen PERLU_TINJAUAN. "
        "Default false = halaman Dokumen hanya menampilkan TERKLASIFIKASI.",
    ),
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Halaman Dokumen default hanya menampilkan dokumen TERKLASIFIKASI.
    Dokumen PERLU_TINJAUAN diakses dari endpoint ``/dokumen/perlu-tinjauan``."""
    items, total = await repo.list_dokumen(
        db,
        uuid.UUID(current.user_id),
        skip=skip,
        limit=limit,
        label_id=label_id,
        status=None if include_review else status_mod.TERKLASIFIKASI,
    )
    # list_dokumen sudah selectinload relasi, jadi boleh pakai _to_dokumen_out langsung.
    return DokumenListResponse(
        items=[_to_dokumen_out(d) for d in items],
        total=total, skip=skip, limit=limit,
    )


@router.get("/dokumen/perlu-tinjauan", response_model=DokumenListResponse)
async def list_perlu_tinjauan(
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Antrian dokumen PERLU_TINJAUAN untuk halaman Upload.

    User memilih label final di sini → status berubah ke TERKLASIFIKASI
    dan dokumen pindah ke halaman Dokumen.
    """
    user_uuid = uuid.UUID(current.user_id)
    items = await repo.list_review_queue(db, user_uuid)
    # Hitung total = jumlah item (capped 50). Untuk UI kecil ini cukup;
    # antrian tinjauan biasanya tidak sampai ratusan.
    return DokumenListResponse(
        items=[_to_dokumen_out(d) for d in items],
        total=len(items),
        skip=0,
        limit=len(items),
    )


@router.patch("/dokumen/{doc_id}/konfirmasi-label", response_model=DokumenOut)
async def konfirmasi_label(
    doc_id: uuid.UUID,
    payload: DokumenUpdate,
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    """Konfirmasi/pilih label final untuk dokumen PERLU_TINJAUAN.

    Setelah endpoint ini sukses, status berubah ke TERKLASIFIKASI dan
    dokumen muncul di halaman Dokumen. ``payload.id_label_final`` WAJIB
    diisi (alasan endpoint ini ada).
    """
    if payload.id_label_final is None:
        raise HTTPException(400, "id_label_final wajib diisi untuk konfirmasi label")
    doc = await repo.get_dokumen(db, doc_id, uuid.UUID(current.user_id))
    if not doc or doc.is_deleted:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    if doc.status != status_mod.PERLU_TINJAUAN:
        raise HTTPException(
            409,
            f"Dokumen ini berstatus {doc.status}, tidak perlu tinjauan",
        )
    updated = await repo.set_dokumen_status(
        db,
        doc,
        status=status_mod.TERKLASIFIKASI,
        id_label_final=payload.id_label_final,
        mark_manual_label=True,
    )
    # Update metadata lain (nama_file_sistem / tags) bila dikirim.
    if payload.nama_file_sistem is not None or payload.tags is not None:
        updated = await repo.update_dokumen_metadata(
            db,
            doc,
            nama_file_sistem=payload.nama_file_sistem,
            tags=payload.tags,
        )
    await db.commit()

    # Kalau dokumen sudah tercermin ke Google Drive, pindahkan file-nya ke
    # folder label final yang baru (mis. dari "KRS" ke "Transkrip").
    if doc.path_minio:
        try:
            final_label = (
                await db.execute(
                    select(m.Label).where(m.Label.id_label == payload.id_label_final)
                )
            ).scalar_one_or_none()
            if final_label is not None:
                await gdrive_move_document(
                    db, uuid.UUID(current.user_id), doc.path_minio, final_label.nama_label
                )
        except Exception:
            # Masalah Google Drive tidak boleh menggagalkan konfirmasi label.
            logger.warning("Gagal memindahkan file Google Drive saat konfirmasi label", exc_info=True)

    return await _dokumen_to_pydantic(db, doc_id)


@router.get("/dokumen/{doc_id}", response_model=DokumenOut)
async def get_dokumen(
    doc_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await repo.get_dokumen(db, doc_id, uuid.UUID(current.user_id))
    if not doc or doc.is_deleted:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    # repo.get_dokumen sudah selectinload relasi.
    return _to_dokumen_out(doc)


@router.get("/dokumen/{doc_id}/download-url")
async def get_download_url(
    doc_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-DOC-03: kembalikan presigned URL, expire 60 detik."""
    doc = await repo.get_dokumen(db, doc_id, uuid.UUID(current.user_id))
    if not doc or doc.is_deleted or not doc.path_minio:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    try:
        url = await presigned_get_url(doc.path_minio)
    except MinioUnavailable as exc:
        raise HTTPException(503, str(exc))
    return {"url": url, "expires_in": settings.PRESIGNED_EXPIRES_SECONDS}


@router.get("/dokumen/{doc_id}/raw")
async def download_raw(
    doc_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-DOC-03 alt: stream file lewat API kalau klien tidak bisa pakai presigned URL."""
    doc = await repo.get_dokumen(db, doc_id, uuid.UUID(current.user_id))
    if not doc or doc.is_deleted or not doc.path_minio:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    try:
        streamer = stream_object(doc.path_minio)
    except MinioUnavailable as exc:
        raise HTTPException(503, str(exc))
    from fastapi.responses import StreamingResponse
    return StreamingResponse(
        streamer,
        media_type=doc.tipe_file or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{doc.nama_file_sistem}"'},
    )


@router.patch("/dokumen/{doc_id}", response_model=DokumenOut)
async def edit_dokumen(
    doc_id: uuid.UUID,
    payload: DokumenUpdate,
    current: CurrentUser = Depends(require_web_user),
    db: AsyncSession = Depends(get_db),
):
    """F-DOC-04: edit metadata."""
    doc = await repo.get_dokumen(db, doc_id, uuid.UUID(current.user_id))
    if not doc or doc.is_deleted:
        raise HTTPException(404, "Dokumen tidak ditemukan")
    updated = await repo.update_dokumen_metadata(
        db, doc,
        nama_file_sistem=payload.nama_file_sistem,
        id_label_final=payload.id_label_final,
        tags=payload.tags,
    )
    await db.commit()
    # Re-fetch with relationships populated via helper async.
    return await _dokumen_to_pydantic(db, doc_id)


@router.delete("/dokumen/{doc_id}", status_code=204)
async def delete_dokumen(
    doc_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-DOC-05: hard-delete permanen dari PostgreSQL, MinIO, dan pulihkan kuota."""
    doc = await repo.get_dokumen(db, doc_id, uuid.UUID(current.user_id))
    if doc and doc.path_minio:
        # Buang juga salinan di Google Drive user.
        try:
            await gdrive_trash_document(db, uuid.UUID(current.user_id), doc.path_minio)
        except Exception:
            logger.warning("Gagal membuang file Google Drive saat hapus dokumen", exc_info=True)

    try:
        deleted = await repo.hard_delete_dokumen(db, doc_id, uuid.UUID(current.user_id))
    except MinioUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Gagal menghapus file dari penyimpanan server: {exc}",
        ) from exc

    if not deleted:
        raise HTTPException(404, "Dokumen tidak ditemukan")


# SEARCH
# ═══════════════════════════════════════════════════════════════════════════
@router.get("/dokumen/search/by-name", response_model=List[SearchResult])
async def search_name(
    q: str = Query(..., min_length=1),
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-SRC-02."""
    docs = await repo.search_by_name(db, uuid.UUID(current.user_id), q)
    return [
        SearchResult(
            id=d.id,
            nama_file_sistem=d.nama_file_sistem,
            nama_file_asli=d.nama_file_asli,
            label_nama=d.label.nama_label if d.label else "",
            tipe_file=d.tipe_file,
            waktu_upload=d.waktu_upload,
        )
        for d in docs
    ]


@router.get("/dokumen/search/by-metadata", response_model=List[SearchResult])
async def search_metadata(
    label_id: Optional[int] = None,
    tag_id: Optional[int] = None,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-SRC-03."""
    docs = await repo.search_by_label_and_tag(
        db, uuid.UUID(current.user_id), label_id=label_id, tag_id=tag_id,
    )
    return [
        SearchResult(
            id=d.id,
            nama_file_sistem=d.nama_file_sistem,
            nama_file_asli=d.nama_file_asli,
            label_nama=d.label.nama_label if d.label else "",
            tipe_file=d.tipe_file,
            waktu_upload=d.waktu_upload,
        )
        for d in docs
    ]


@router.get("/dokumen/search/fulltext", response_model=List[SearchResult])
async def search_fulltext(
    q: str = Query(..., min_length=2),
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """F-SRC-04: PostgreSQL FTS di kolom teks_tsvector."""
    pairs = await repo.search_fulltext(db, uuid.UUID(current.user_id), q)
    return [
        SearchResult(
            id=doc.id,
            nama_file_sistem=doc.nama_file_sistem,
            nama_file_asli=doc.nama_file_asli,
            label_nama=doc.label.nama_label if doc.label else "",
            tipe_file=doc.tipe_file,
            waktu_upload=doc.waktu_upload,
            snippet=snippet,
        )
        for doc, snippet in pairs
    ]


# ═══════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════
@router.get("/dashboard/categories", response_model=List[CategoryStat])
async def dashboard_categories(
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await repo.category_stats(db, uuid.UUID(current.user_id))
    return [CategoryStat(label=name, count=cnt, total_bytes=tb) for name, cnt, tb in rows]


@router.get("/dashboard/storage", response_model=StorageStat)
async def dashboard_storage(
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    used, quota, file_count = await repo.storage_stats(db, uuid.UUID(current.user_id))
    pct = (used / quota * 100.0) if quota > 0 else 0.0
    return StorageStat(
        used_bytes=used, quota_bytes=quota,
        used_pct=round(pct, 2), file_count=file_count,
    )


@router.post("/auth/send-otp")
async def send_otp(payload: SendOtpIn, db: AsyncSession = Depends(get_db)):
    """Kirim OTP ke email (bisa untuk registrasi/aktivasi akun)."""
    otp = generate_otp(6)
    await repo.create_email_verification(db, payload.email, otp, expires_minutes=10)
    await db.commit()

    # Kirim email (background task atau langsung)
    try:
        await send_email_otp(payload.email, otp)
    except Exception as exc:
        logger.exception("Gagal kirim email OTP ke %s", payload.email)
        raise HTTPException(500, "Gagal mengirimkan kode OTP")

    return {"message": "Kode OTP telah dikirim ke email"}


# ── UI: /activate ─────────────────────────────────────────────────────────
@router.post("/auth/activate")
async def activate_account(payload: VerifyOtpIn, db: AsyncSession = Depends(get_db)):
    """Aktivasi akun baru dengan memvalidasi OTP."""
    user = await repo.get_user_by_email(db, payload.email)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")
    if user.is_active:
        return {"message": "Akun sudah aktif, silakan login"}

    valid = await repo.verify_otp(db, payload.email, payload.otp)
    if not valid:
        raise HTTPException(400, "Kode OTP salah atau telah kedaluwarsa")

    await repo.activate_user(db, payload.email)
    await db.commit()
    return {"message": "Akun berhasil diaktifkan. Silakan login."}


# ── UI: /reset-password (Request OTP Lupa Password) ───────────────────────
@router.post("/auth/forgot-password")
async def forgot_password(
    payload: SendOtpIn = Body(...),  # <--- Tambahkan Body(...) di sini
    db: AsyncSession = Depends(get_db),
):
  user = await repo.get_user_by_email(db, payload.email)
  if user:
    otp = generate_otp(6)
    await repo.create_email_verification(
        db, payload.email, otp, expires_minutes=10
    )
    await db.commit()
    try:
      await send_email_otp(
          payload.email, otp, purpose="Reset Password"
      )  # sesuaikan nama fungsinya
    except Exception:
      logger.exception(
          "Gagal kirim email OTP reset password ke %s", payload.email
      )

  return {"message": "Jika email terdaftar, kode verifikasi telah dikirimkan"}


# ── UI: /reset-password (Submit Reset Password) ───────────────────────────
@router.post("/auth/reset-password")
async def reset_password(payload: ResetPasswordIn, db: AsyncSession = Depends(get_db)):
    """Verifikasi OTP sekaligus update password baru."""
    user = await repo.get_user_by_email(db, payload.email)
    if not user:
        raise HTTPException(404, "User tidak ditemukan")

    valid = await repo.verify_otp(db, payload.email, payload.otp)
    if not valid:
        raise HTTPException(400, "Kode OTP salah atau telah kedaluwarsa")

    ok = await repo.update_user_password(
        db,
        user.id,
        hash_password(payload.new_password),
    )
    if not ok:
        raise HTTPException(500, "Gagal memperbarui password")

    await db.commit()
    return {"message": "Password berhasil diubah. Silakan login dengan password baru."}