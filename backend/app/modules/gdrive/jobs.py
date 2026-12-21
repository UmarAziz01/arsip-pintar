"""Job retry sinkronisasi Google Drive.

Mirror normal terjadi saat upload (background task per-request). Job ini
menutup celah yang tidak tertangkap task itu:

  - Worker restart / crash saat upload ke Google → record tetap PENDING.
  - User belum connect Google Drive saat upload → record tidak pernah dibuat.
  - Error jaringan / Google 5xx saat mirror → record FAILED.

Job berjalan berkala di proses backend (single worker) dan hanya menyentuh
dokumen milik user yang sudah mengotorisasi Google Drive-nya.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import AsyncSessionLocal
from app.core.minio import read_object
from app.modules.dokumen import models as dm
from app.modules.gdrive import models as gm
from app.modules.gdrive import service

logger = logging.getLogger(__name__)

#: Berapa dokumen maksimum yang diproses per user per putaran.
MAX_DOCS_PER_USER = 50

_task: asyncio.Task | None = None


def _pending_query(user_id: uuid.UUID):
    """Dokumen user yang belum punya salinan Drive yang sukses."""
    return (
        select(dm.Dokumen)
        .options(selectinload(dm.Dokumen.label))
        .outerjoin(
            gm.GoogleDriveFile,
            (gm.GoogleDriveFile.id_user == dm.Dokumen.id_user)
            & (gm.GoogleDriveFile.object_key == dm.Dokumen.path_minio),
        )
        .where(
            dm.Dokumen.id_user == user_id,
            dm.Dokumen.is_deleted.is_(False),
            dm.Dokumen.path_minio.is_not(None),
            (gm.GoogleDriveFile.id.is_(None)) | (gm.GoogleDriveFile.status != service.STATUS_SYNCED),
        )
        .order_by(dm.Dokumen.waktu_upload.desc())
        .limit(MAX_DOCS_PER_USER)
    )


async def retry_pending_documents(db, user_id: uuid.UUID) -> dict[str, Any]:
    """Coba salin ulang dokumen user yang belum ada di Google Drive."""
    docs = (await db.execute(_pending_query(user_id))).scalars().all()

    synced = failed = 0
    for doc in docs:
        try:
            data = await read_object(doc.path_minio)
        except Exception:
            logger.warning("Gagal baca object MinIO %s untuk retry", doc.path_minio)
            failed += 1
            continue

        status = await service.mirror_document(
            db,
            user_id,
            doc.path_minio,
            doc.nama_file_sistem or doc.nama_file_asli,
            doc.label.nama_label if doc.label else None,
            data,
            doc.tipe_file,
            id_dokumen=doc.id,
        )
        if status == service.STATUS_SYNCED:
            synced += 1
        elif status != service.STATUS_SKIPPED:
            failed += 1

    return {"total": len(docs), "synced": synced, "failed": failed}


async def run_once() -> dict[str, Any]:
    """Satu putaran retry untuk semua user yang sudah connect Google Drive."""
    from app.core.gdrive_config import get_gdrive_config

    cfg = get_gdrive_config()
    if not cfg.enabled or not cfg.mirror_enabled:
        return {"users": 0, "synced": 0, "failed": 0, "message": "Google Drive nonaktif."}

    async with AsyncSessionLocal() as db:
        user_ids = (
            (
                await db.execute(
                    select(gm.GoogleDriveToken.id_user).where(
                        gm.GoogleDriveToken.refresh_token.is_not(None)
                    )
                )
            )
            .scalars()
            .all()
        )

        synced = failed = 0
        for user_id in user_ids:
            try:
                result = await retry_pending_documents(db, user_id)
                synced += result["synced"]
                failed += result["failed"]
            except Exception:
                logger.exception("Retry sinkronisasi Google Drive gagal untuk user %s", user_id)

    message = f"{synced} dokumen disalin, {failed} gagal."
    logger.info("Retry sinkronisasi Google Drive: %s", message)
    return {"users": len(user_ids), "synced": synced, "failed": failed, "message": message}


async def _loop(interval_seconds: int) -> None:
    """Loop utama job — tidur antar putaran."""
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Job retry Google Drive gagal pada satu putaran")


def start(interval_seconds: int) -> None:
    """Nyalakan job retry berkala (idempotent)."""
    global _task
    if interval_seconds <= 0:
        logger.info("Job retry Google Drive dimatikan (interval <= 0).")
        return
    if _task is not None and not _task.done():
        return
    _task = asyncio.create_task(_loop(interval_seconds))
    logger.info("Job retry Google Drive aktif setiap %s detik.", interval_seconds)


async def stop() -> None:
    """Hentikan job retry."""
    global _task
    if _task is None:
        return
    _task.cancel()
    try:
        await _task
    except (asyncio.CancelledError, Exception):
        pass
    _task = None
