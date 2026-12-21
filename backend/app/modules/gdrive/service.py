"""Logika bisnis integrasi Google Drive.

Alur mirroring:
  1. User connect Google Drive-nya sendiri lewat OAuth2 (lihat router).
  2. Setiap dokumen yang tersimpan di MinIO ikut di-copy ke Drive user:
     ``My Drive / Arsip Pintar / <label klasifikasi> / <nama file>``.
  3. Pemetaan disimpan di tabel ``google_drive_files`` supaya mirroring
     idempoten (dokumen yang sama tidak ter-upload dua kali).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import gdrive
from app.core import gdrive_config
from app.modules.gdrive import models as gm

logger = logging.getLogger(__name__)

#: Nama folder utama di Drive user.
ROOT_FOLDER_LABEL = "__root__"
#: Subfolder hasil klasifikasi dokumen.
FOLDER_LABELS: tuple[str, ...] = ("KRS", "KHS", "Transkrip", "Sertifikat")
#: Label lain (mis. "Lainnya") → diletakkan di folder "Lainnya".
DEFAULT_LABEL = "Lainnya"

STATUS_SYNCED = "SYNCED"
STATUS_FAILED = "FAILED"
STATUS_PENDING = "PENDING"
STATUS_SKIPPED = "SKIPPED"


# ── Token ────────────────────────────────────────────────────────────────
async def get_token(db: AsyncSession, user_id: uuid.UUID) -> Optional[gm.GoogleDriveToken]:
    res = await db.execute(
        select(gm.GoogleDriveToken).where(gm.GoogleDriveToken.id_user == user_id)
    )
    return res.scalar_one_or_none()


async def store_token(
    db: AsyncSession, user_id: uuid.UUID, payload: dict
) -> gm.GoogleDriveToken:
    """Simpan hasil penukaran code → token (refresh token dienkripsi)."""
    refresh_token = payload.get("refresh_token") or ""
    if not refresh_token:
        raise gdrive.GoogleError("Google tidak memberi refresh token. Coba hubungkan ulang.")

    record = await get_token(db, user_id)
    if record is None:
        record = gm.GoogleDriveToken(id_user=user_id)
        db.add(record)

    record.refresh_token = gdrive.encrypt_secret(refresh_token)
    await db.flush()

    access_token = payload.get("access_token") or ""
    if access_token:
        record.access_token = gdrive.encrypt_secret(access_token)
        record.expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=int(payload.get("expires_in") or 3600)
        )
    record.scope = payload.get("scope") or gdrive_config.get_gdrive_config().scopes

    try:
        about = await gdrive.get_about(access_token)
        record.google_email = about.get("email") or None
    except gdrive.GoogleError:
        logger.warning("Gagal ambil profil Google untuk user %s", user_id)

    await db.commit()
    await db.refresh(record)
    return record


async def ensure_access_token(db: AsyncSession, user_id: uuid.UUID) -> Optional[str]:
    """Kembalikan access token valid — refresh otomatis bila kedaluwarsa."""
    record = await get_token(db, user_id)
    if record is None:
        return None

    now = datetime.now(timezone.utc)
    if record.access_token and record.expires_at and record.expires_at > now + timedelta(minutes=2):
        try:
            return gdrive.decrypt_secret(record.access_token)
        except gdrive.GoogleError:
            pass

    try:
        refresh_token = gdrive.decrypt_secret(record.refresh_token)
    except gdrive.GoogleError:
        return None

    try:
        payload = await gdrive.refresh_access_token(refresh_token)
    except gdrive.GoogleError as exc:
        logger.warning("Refresh token Google gagal untuk user %s: %s", user_id, exc)
        return None

    access_token = payload.get("access_token") or ""
    if not access_token:
        return None
    record.access_token = gdrive.encrypt_secret(access_token)
    record.expires_at = now + timedelta(seconds=int(payload.get("expires_in") or 3600))
    if payload.get("refresh_token"):
        record.refresh_token = gdrive.encrypt_secret(payload["refresh_token"])
    await db.commit()
    return access_token


async def disconnect(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Putuskan akun Google user (revoke token + hapus data lokal)."""
    record = await get_token(db, user_id)
    if record is not None:
        token = None
        if record.access_token:
            try:
                token = gdrive.decrypt_secret(record.access_token)
            except gdrive.GoogleError:
                token = None
        if token:
            await gdrive.revoke_token(token)
        await db.delete(record)
    folders = (
        await db.execute(select(gm.GoogleDriveFolder).where(gm.GoogleDriveFolder.id_user == user_id))
    ).scalars().all()
    for folder in folders:
        await db.delete(folder)
    await db.commit()


# ── Folder ───────────────────────────────────────────────────────────────
async def resolve_folder(
    db: AsyncSession, user_id: uuid.UUID, access_token: str, label: str
) -> tuple[str, str]:
    """Pastikan folder tersedia, kembalikan (folder_id, parent_id).

    ``label`` = ROOT_FOLDER_LABEL → folder utama "Arsip Pintar" di root Drive.
    Selain itu → subfolder di dalam folder utama.
    """
    is_root = label == ROOT_FOLDER_LABEL
    parent_id = "root"

    if not is_root:
        parent_id, _ = await resolve_folder(db, user_id, access_token, ROOT_FOLDER_LABEL)

    cached = (
        await db.execute(
            select(gm.GoogleDriveFolder).where(
                gm.GoogleDriveFolder.id_user == user_id,
                gm.GoogleDriveFolder.label == label,
            )
        )
    ).scalar_one_or_none()

    if cached is not None:
        return cached.drive_folder_id, (cached.parent_folder_id or "root")

    folder_name = (
        gdrive_config.get_gdrive_config().root_folder.strip() or "Arsip Pintar"
    ) if is_root else label

    found = await gdrive.find_folder(access_token, folder_name, parent_id)
    if not found:
        found = await gdrive.create_folder(access_token, folder_name, parent_id)

    db.add(
        gm.GoogleDriveFolder(
            id_user=user_id,
            label=label,
            drive_folder_id=found,
            parent_folder_id=parent_id,
        )
    )
    await db.commit()
    return found, parent_id


def normalize_label(label: Optional[str]) -> str:
    """Cocokkan label klasifikasi ke nama folder Drive."""
    value = (label or "").strip()
    if not value:
        return DEFAULT_LABEL
    for known in FOLDER_LABELS:
        if value.lower() == known.lower():
            return known
    return value


# ── Mirroring dokumen ────────────────────────────────────────────────────
async def mirror_document(
    db: AsyncSession,
    user_id: uuid.UUID,
    object_key: str,
    file_name: str,
    label: Optional[str],
    data: bytes,
    content_type: str = "application/octet-stream",
    id_dokumen: Optional[uuid.UUID] = None,
) -> str:
    """Copy satu dokumen ke Google Drive. Return status ("SYNCED"/"FAILED"/"SKIPPED")."""
    cfg = gdrive_config.get_gdrive_config()
    if not cfg.enabled or not cfg.mirror_enabled:
        return STATUS_SKIPPED

    # User yang belum connect Google Drive → dilewati, bukan error.
    if await get_token(db, user_id) is None:
        return STATUS_SKIPPED

    existing = (
        await db.execute(
            select(gm.GoogleDriveFile).where(
                gm.GoogleDriveFile.id_user == user_id,
                gm.GoogleDriveFile.object_key == object_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status == STATUS_SYNCED:
        return STATUS_SKIPPED

    record = existing
    if record is None:
        record = gm.GoogleDriveFile(
            id_user=user_id,
            object_key=object_key,
            id_dokumen=id_dokumen,
            status=STATUS_PENDING,
        )
        db.add(record)

    access_token = await ensure_access_token(db, user_id)
    if not access_token:
        record.status = STATUS_FAILED
        await db.commit()
        return "FAILED"

    folder_label = normalize_label(label)
    try:
        folder_id, _ = await resolve_folder(db, user_id, access_token, folder_label)
        uploaded = await gdrive.upload_file(
            access_token,
            file_name,
            folder_id,
            data,
            content_type,
            description=f"Mirror Arsip Pintar — label: {folder_label}",
        )
    except gdrive.GoogleError as exc:
        logger.warning("Mirror ke Google Drive gagal (%s): %s", object_key, exc)
        record.status = STATUS_FAILED
        await db.commit()
        return "FAILED"

    record.drive_file_id = uploaded.get("id")
    record.drive_web_url = uploaded.get("webViewLink") or gdrive.web_view_link(uploaded.get("id", ""))
    record.folder_label = folder_label
    record.status = STATUS_SYNCED
    record.synced_at = datetime.now(timezone.utc)
    if id_dokumen:
        record.id_dokumen = id_dokumen
    await db.commit()
    return "SYNCED"


async def move_document(
    db: AsyncSession, user_id: uuid.UUID, object_key: str, new_label: Optional[str]
) -> bool:
    """Pindahkan file Drive ke folder label lain (dipakai saat label final berubah)."""
    record = (
        await db.execute(
            select(gm.GoogleDriveFile).where(
                gm.GoogleDriveFile.id_user == user_id,
                gm.GoogleDriveFile.object_key == object_key,
            )
        )
    ).scalar_one_or_none()
    if record is None or record.status != STATUS_SYNCED or not record.drive_file_id:
        return False

    target_label = normalize_label(new_label)
    if target_label == record.folder_label:
        return False

    access_token = await ensure_access_token(db, user_id)
    if not access_token:
        return False

    try:
        target_id, _ = await resolve_folder(db, user_id, access_token, target_label)
        old_parent = None
        if record.folder_label:
            old_parent, _ = await resolve_folder(db, user_id, access_token, record.folder_label)
        await gdrive.move_file(
            access_token, record.drive_file_id, target_id, old_parent
        )
    except gdrive.GoogleError as exc:
        logger.warning("Gagal memindahkan file Drive (%s): %s", object_key, exc)
        return False

    record.folder_label = target_label
    await db.commit()
    return True


async def trash_document(db: AsyncSession, user_id: uuid.UUID, object_key: str) -> bool:
    """Kirim file Drive ke sampah saat dokumen dihapus."""
    record = (
        await db.execute(
            select(gm.GoogleDriveFile).where(
                gm.GoogleDriveFile.id_user == user_id,
                gm.GoogleDriveFile.object_key == object_key,
            )
        )
    ).scalar_one_or_none()
    if record is None or not record.drive_file_id:
        return False

    access_token = await ensure_access_token(db, user_id)
    if not access_token:
        return False
    try:
        await gdrive.trash_file(access_token, record.drive_file_id)
    except gdrive.GoogleError as exc:
        logger.warning("Gagal menghapus file Drive (%s): %s", object_key, exc)
        return False

    record.status = STATUS_FAILED
    record.drive_file_id = None
    await db.commit()
    return True


def schedule_mirror(
    user_id: uuid.UUID,
    object_key: str,
    file_name: str,
    label: Optional[str],
    data: bytes,
    content_type: str = "application/octet-stream",
    id_dokumen: Optional[uuid.UUID] = None,
) -> None:
    """Jadwalkan mirroring ke Google Drive tanpa menahan response upload.

    Dipanggil setelah object tersimpan di MinIO. Task berjalan di
    background — kalau Google error, upload MinIO tetap dianggap sukses.
    """
    cfg = gdrive_config.get_gdrive_config()
    if not cfg.enabled or not cfg.mirror_enabled:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(
        _run_mirror(user_id, object_key, file_name, label, data, content_type, id_dokumen)
    )


async def _run_mirror(
    user_id: uuid.UUID,
    object_key: str,
    file_name: str,
    label: Optional[str],
    data: bytes,
    content_type: str,
    id_dokumen: Optional[uuid.UUID],
) -> None:
    from app.core.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as session:
            await mirror_document(
                session, user_id, object_key, file_name, label, data, content_type, id_dokumen
            )
    except Exception:
        logger.exception("Mirroring ke Google Drive gagal untuk %s", object_key)


async def count_synced(db: AsyncSession, user_id: uuid.UUID) -> tuple[int, Optional[datetime]]:
    res = await db.execute(
        select(
            func.count(gm.GoogleDriveFile.id),
            func.max(gm.GoogleDriveFile.synced_at),
        ).where(
            gm.GoogleDriveFile.id_user == user_id,
            gm.GoogleDriveFile.status == STATUS_SYNCED,
        )
    )
    count, last = res.one()
    return int(count or 0), last


async def sync_all_documents(db: AsyncSession, user_id: uuid.UUID) -> dict:
    """Salin semua dokumen user yang belum ada di Google Drive.

    Dipakai untuk dokumen yang terupload SEBELUM Google Drive diaktifkan.
    """
    from sqlalchemy.orm import selectinload

    from app.core.minio import read_object
    from app.modules.dokumen import models as dm

    docs = (
        await db.execute(
            select(dm.Dokumen)
            .options(selectinload(dm.Dokumen.label), selectinload(dm.Dokumen.ocr_metadata))
            .where(dm.Dokumen.id_user == user_id, dm.Dokumen.is_deleted.is_(False))
        )
    ).scalars().all()

    synced = failed = skipped = 0
    for doc in docs:
        if not doc.path_minio:
            continue
        existing = (
            await db.execute(
                select(gm.GoogleDriveFile).where(
                    gm.GoogleDriveFile.id_user == user_id,
                    gm.GoogleDriveFile.object_key == doc.path_minio,
                )
            )
        ).scalar_one_or_none()
        if existing is not None and existing.status == STATUS_SYNCED:
            skipped += 1
            continue

        try:
            data = await read_object(doc.path_minio)
        except Exception:
            logger.warning("Gagal baca object MinIO %s untuk sinkronisasi", doc.path_minio)
            failed += 1
            continue

        label = doc.label.nama_label if doc.label else None
        if not label and doc.ocr_metadata and doc.ocr_metadata.label_prediksi:
            predicted = (
                await db.execute(
                    select(dm.Label).where(dm.Label.id_label == doc.ocr_metadata.label_prediksi)
                )
            ).scalar_one_or_none()
            label = predicted.nama_label if predicted else None

        status = await mirror_document(
            db,
            user_id,
            doc.path_minio,
            doc.nama_file_sistem or doc.nama_file_asli,
            label,
            data,
            doc.tipe_file,
            id_dokumen=doc.id,
        )
        if status == "SYNCED":
            synced += 1
        elif status == "SKIPPED":
            skipped += 1
        else:
            failed += 1

    return {
        "total": len(docs),
        "synced": synced,
        "failed": failed,
        "skipped": skipped,
        "message": f"{synced} dokumen disalin, {skipped} sudah ada, {failed} gagal.",
    }
