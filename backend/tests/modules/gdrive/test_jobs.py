"""Test job retry sinkronisasi Google Drive.

Job menyalin ulang dokumen yang belum punya salinan Drive yang sukses:
- record PENDING/FAILED (mis. worker restart saat upload ke Google)
- dokumen tanpa record sama sekali (user upload sebelum connect Drive)
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core import gdrive_config
from app.modules.dokumen import models as dm
from app.modules.gdrive import jobs, service
from app.modules.gdrive import models as gm

USER_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
OTHER_USER_ID = uuid.UUID("22222222-3333-4444-5555-666666666666")


@pytest.fixture(autouse=True)
def override_file(tmp_path, monkeypatch):
    """Override file diarahkan ke tmp — file konfigurasi asli tidak tersentuh."""
    path = tmp_path / "gdrive_config.json"
    monkeypatch.setattr(
        gdrive_config.settings, "GOOGLE_DRIVE_CONFIG_FILE", str(path), raising=False
    )
    return path


@pytest.fixture
def gdrive_env(monkeypatch):
    monkeypatch.setattr(gdrive_config.settings, "GOOGLE_DRIVE_ENABLED", True, raising=False)
    monkeypatch.setattr(gdrive_config.settings, "GOOGLE_DRIVE_MIRROR_ENABLED", True, raising=False)
    monkeypatch.setattr(gdrive_config.settings, "GOOGLE_CLIENT_ID", "client-123", raising=False)
    monkeypatch.setattr(gdrive_config.settings, "GOOGLE_CLIENT_SECRET", "secret-123", raising=False)
    monkeypatch.setattr(gdrive_config.settings, "GOOGLE_REDIRECT_URI", "https://be/cb", raising=False)


def _dokumen(user_id, path, nama="arsip.zip"):
    return dm.Dokumen(
        id=uuid.uuid4(),
        id_user=user_id,
        nama_file_asli=nama,
        nama_file_sistem=nama,
        path_minio=path,
        tipe_file="application/zip",
        ukuran_byte=10,
    )


@pytest.mark.asyncio
async def test_query_pilih_dokumen_yang_belum_tersinkron(gdrive_env, monkeypatch):
    """Dokumen dengan record SYNCED tidak boleh ikut diproses."""
    db = AsyncMock()
    stmt = jobs._pending_query(USER_ID)
    compiled = str(stmt)

    assert "google_drive_files" in compiled
    assert "LEFT OUTER JOIN" in compiled.upper()
    assert "is_deleted" in compiled
    assert "path_minio" in compiled


@pytest.mark.asyncio
async def test_retry_menyalin_dokumen_yang_gagal(gdrive_env, monkeypatch):
    db = AsyncMock()
    doc = _dokumen(USER_ID, "u1/dokumen.zip")

    db.execute = AsyncMock(return_value=_rows([doc]))
    monkeypatch.setattr(jobs, "read_object", AsyncMock(return_value=b"data"))
    mirror = AsyncMock(return_value=service.STATUS_SYNCED)
    monkeypatch.setattr(service, "mirror_document", mirror)

    result = await jobs.retry_pending_documents(db, USER_ID)

    assert result == {"total": 1, "synced": 1, "failed": 0}
    mirror.assert_awaited_once()
    args = mirror.await_args.args
    assert args[1] == USER_ID
    assert args[2] == "u1/dokumen.zip"


@pytest.mark.asyncio
async def test_retry_menandai_gagal_kalau_minio_gagal_baca(gdrive_env, monkeypatch):
    db = AsyncMock()
    doc = _dokumen(USER_ID, "u1/dokumen.zip")

    db.execute = AsyncMock(return_value=_rows([doc]))
    monkeypatch.setattr(jobs, "read_object", AsyncMock(side_effect=OSError("MinIO down")))
    mirror = AsyncMock()
    monkeypatch.setattr(service, "mirror_document", mirror)

    result = await jobs.retry_pending_documents(db, USER_ID)

    assert result == {"total": 1, "synced": 0, "failed": 1}
    mirror.assert_not_awaited()


@pytest.mark.asyncio
async def test_retry_melewati_dokumen_yang_sudah_skipped(gdrive_env, monkeypatch):
    """Status SKIPPED (mis. sudah ada di Drive) bukan kegagalan."""
    db = AsyncMock()
    doc = _dokumen(USER_ID, "u1/dokumen.zip")

    db.execute = AsyncMock(return_value=_rows([doc]))
    monkeypatch.setattr(jobs, "read_object", AsyncMock(return_value=b"data"))
    monkeypatch.setattr(service, "mirror_document", AsyncMock(return_value=service.STATUS_SKIPPED))

    result = await jobs.retry_pending_documents(db, USER_ID)

    assert result == {"total": 1, "synced": 0, "failed": 0}


@pytest.mark.asyncio
async def test_run_once_lewat_kalau_gdrive_nonaktif(gdrive_env, monkeypatch):
    monkeypatch.setattr(gdrive_config.settings, "GOOGLE_DRIVE_ENABLED", False, raising=False)

    result = await jobs.run_once()

    assert result["message"] == "Google Drive nonaktif."
    assert result["users"] == 0


class _Rows:
    """Hasil ``db.execute`` yang bisa di-``scalars()``."""

    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


def _rows(rows):
    return _Rows(rows)
