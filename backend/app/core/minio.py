"""MinIO / S3-compatible storage wrapper.

Backend memakai SDK MinIO (synchronous) tapi dibungkus sebagai fungsi async
menggunakan ``asyncio.to_thread`` supaya tidak memblokir event loop FastAPI.

Fungsi yang diekspor sesuai kebutuhan ``app/modules/media/router.py``:
- ``MinioUnavailable``           — exception yang dilempar saat storage tidak bisa dihubungi
- ``build_object_key``           — bangun key path per user / per project
- ``upload_object``              — upload BytesIO ke MinIO
- ``stream_object``              — async iterator untuk StreamingResponse
- ``delete_object``              — hapus 1 object
- ``presigned_get_url``          — URL sementara untuk GET (download)
- ``presigned_put_url``          — URL sementara untuk PUT (direct upload)
- ``create_multipart_upload``    — mulai multipart upload
- ``presigned_upload_part_url``  — URL untuk tiap part
- ``complete_multipart_upload``  — selesaikan multipart
- ``abort_multipart_upload``     — batalkan multipart
- ``ensure_bucket``              — dibuat sekali saat startup

PRD NFR #3: presigned URL expires = 60 detik (``settings.PRESIGNED_EXPIRES_SECONDS``).
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import timedelta
from typing import AsyncIterator, Optional

from minio import Minio
from minio.error import S3Error

from app.core.config import settings

logger = logging.getLogger(__name__)


class MinioUnavailable(Exception):
    """Dipakai router untuk translate jadi HTTP 503."""


def _resolve_endpoint() -> tuple[str, bool]:
    """Endpoint internal yang dipakai SDK (host:port). Strip scheme kalau ada."""
    endpoint = settings.MINIO_ENDPOINT.strip()
    for prefix in ("http://", "https://"):
        if endpoint.startswith(prefix):
            endpoint = endpoint[len(prefix):]
    return endpoint.rstrip("/"), settings.MINIO_SECURE


_client: Optional[Minio] = None


def _get_client() -> Minio:
    global _client
    if _client is None:
        endpoint, secure = _resolve_endpoint()
        _client = Minio(
            endpoint,
            access_key=settings.MINIO_ACCESS_KEY,
            secret_key=settings.MINIO_SECRET_KEY,
            secure=secure,
            region=settings.MINIO_REGION,
        )
    return _client


# Health probe: kalau endpoint MinIO down, kita skip startup probe selama
# ``_skip_until`` detik supaya tidak spam log tiap kali server boot di
# environment yang memang tidak punya MinIO (mis. CI / dev lokal).
import time as _time
_skip_until: float = 0.0


def _swap_endpoint_for_public(url: str) -> str:
    """Presigned URL default menunjuk ke MINIO_ENDPOINT (host internal).
    Browser perlu menunjuk ke MINIO_PUBLIC_ENDPOINT supaya bisa diakses
    lewat tunnel / CDN / domain publik."""
    public = settings.minio_public_endpoint.strip()
    if not public:
        return url
    internal = settings.MINIO_ENDPOINT.strip()
    if internal.startswith(("http://", "https://")):
        internal = internal.split("://", 1)[1].rstrip("/")
    public = public.rstrip("/")
    if public.startswith(("http://", "https://")):
        public = public.split("://", 1)[1]
    return url.replace(internal, public, 1)


async def ensure_bucket() -> None:
    if not settings.MINIO_ENABLED:
        return
    global _skip_until
    if _time.time() < _skip_until:
        return  # sedang masa cooldown, jangan spam log
    def _do() -> None:
        client = _get_client()
        if not client.bucket_exists(settings.MINIO_BUCKET):
            client.make_bucket(settings.MINIO_BUCKET)
            logger.info("Bucket MinIO '%s' dibuat", settings.MINIO_BUCKET)
    try:
        await _run_sync(_do)
        _skip_until = 0.0  # sukses, reset cooldown
    except S3Error as exc:
        _skip_until = _time.time() + 60.0  # jangan retry 1 menit
        logger.warning(
            "MinIO unreachable saat ensure_bucket (%s). Akan dicoba lagi 60 detik. "
            "Kalau ini dev environment tanpa MinIO, set MINIO_ENABLED=false.",
            exc,
        )
    except Exception as exc:
        _skip_until = _time.time() + 60.0
        # urllib3 MaxRetry default MinIO SDK = 3 retry dgn backoff. Kalau
        # endpoint benar-benar down, satu call saja bisa makan 10+ detik.
        logger.warning(
            "Gagal ensure_bucket: %s. Cooldown 60 detik sebelum coba lagi.",
            type(exc).__name__,
        )


async def _run_sync(func, *args, **kwargs):
    """Jalankan fungsi sinkron MinIO di thread pool."""
    import asyncio
    return await asyncio.to_thread(func, *args, **kwargs)


def build_object_key(user_id, file_name: str) -> str:
    """Key per-file dengan UUID prefix supaya nama asli tidak konflik
    dan path traversal tidak bisa keluar dari folder user."""
    safe_name = file_name.replace("/", "_").replace("\\", "_").strip() or "file"
    return f"users/{user_id}/dokumen/{uuid.uuid4().hex}_{safe_name}"


def build_project_key(user_id, project_id: str, relative_path: str) -> str:
    safe = relative_path.replace("\\", "/").lstrip("/")
    return f"users/{user_id}/projects/{project_id}/{safe}"


async def upload_object(
    object_key: str,
    data: io.BytesIO,
    length: int,
    content_type: str = "application/octet-stream",
) -> None:
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    def _do() -> None:
        data.seek(0)
        _get_client().put_object(
            settings.MINIO_BUCKET,
            object_key,
            data,
            length=length,
            content_type=content_type,
        )
    try:
        await _run_sync(_do)
    except S3Error as exc:
        raise MinioUnavailable(f"Upload MinIO gagal: {exc}") from exc


async def read_object(object_key: str) -> bytes:
    """Baca seluruh isi object ke RAM.

    Dipakai saat sinkronisasi ke Google Drive — file dikirim per dokumen,
    jadi ukurannya sudah dibatasi MAX_FILE_SIZE_BYTES (10 MB).
    """
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    def _do() -> bytes:
        response = _get_client().get_object(settings.MINIO_BUCKET, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()
    try:
        return await _run_sync(_do)
    except S3Error as exc:
        raise MinioUnavailable(f"Baca MinIO gagal: {exc}") from exc


async def delete_object(object_key: str) -> None:
    if not settings.MINIO_ENABLED:
        return
    def _do() -> None:
        _get_client().remove_object(settings.MINIO_BUCKET, object_key)
    try:
        await _run_sync(_do)
    except S3Error as exc:
        if exc.code in ("NoSuchKey", "NoSuchObject"):
            logger.info("Object %s sudah tidak ada di MinIO", object_key)
            return
        raise MinioUnavailable(f"Hapus MinIO gagal: {exc}") from exc


async def presigned_get_url(object_key: str, expires_seconds: Optional[int] = None) -> str:
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    seconds = expires_seconds if expires_seconds is not None else settings.PRESIGNED_EXPIRES_SECONDS
    def _do() -> str:
        return _get_client().presigned_get_object(
            settings.MINIO_BUCKET, object_key, expires=timedelta(seconds=seconds)
        )
    try:
        url = await _run_sync(_do)
    except S3Error as exc:
        raise MinioUnavailable(f"Presigned GET gagal: {exc}") from exc
    return _swap_endpoint_for_public(url)


async def presigned_put_url(
    object_key: str,
    expires_seconds: Optional[int] = None,
) -> str:
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    seconds = expires_seconds if expires_seconds is not None else settings.PRESIGNED_EXPIRES_SECONDS
    def _do() -> str:
        return _get_client().presigned_put_object(
            settings.MINIO_BUCKET, object_key, expires=timedelta(seconds=seconds)
        )
    try:
        url = await _run_sync(_do)
    except S3Error as exc:
        raise MinioUnavailable(f"Presigned PUT gagal: {exc}") from exc
    return _swap_endpoint_for_public(url)


async def stream_object(object_key: str) -> AsyncIterator[bytes]:
    """Async generator: stream body object dari MinIO chunk demi chunk.

    Dipakai oleh ``StreamingResponse`` agar tidak membaca seluruh file
    ke memori sekaligus (tetap RAM-friendly untuk file besar)."""
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    import asyncio

    loop = asyncio.get_running_loop()

    def _open():
        return _get_client().get_object(settings.MINIO_BUCKET, object_key)

    response = await loop.run_in_executor(None, _open)
    try:
        while True:
            chunk = await loop.run_in_executor(None, response.read, 64 * 1024)
            if not chunk:
                break
            yield chunk
    finally:
        await loop.run_in_executor(None, response.close)
        await loop.run_in_executor(None, response.release_conn)


# ── Multipart upload (dipakai client besar / browser direct upload) ───────

async def create_multipart_upload(object_key: str, content_type: str = "application/octet-stream") -> str:
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    def _do() -> str:
        return _get_client().presigned_initiate_multipart_upload_form(
            bucket_name=settings.MINIO_BUCKET,
            object_name=object_key,
            expires=timedelta(seconds=settings.PRESIGNED_EXPIRES_SECONDS),
        )
    # presigned_initiate_multipart_upload_form tidak tersedia di semua versi;
    # fallback ke initiate_multipart_upload yang mengembalikan upload_id langsung.
    try:
        return await _run_sync(_do)
    except (S3Error, AttributeError) as exc:
        def _do2() -> str:
            return _get_client().initiate_multipart_upload(
                settings.MINIO_BUCKET, object_key
            ).upload_id
        try:
            return await _run_sync(_do2)
        except S3Error as exc2:
            raise MinioUnavailable(f"Initiate multipart gagal: {exc2}") from exc2


async def presigned_upload_part_url(
    object_key: str,
    upload_id: str,
    part_number: int,
    expires_seconds: Optional[int] = None,
) -> str:
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    seconds = expires_seconds if expires_seconds is not None else settings.PRESIGNED_EXPIRES_SECONDS
    def _do() -> str:
        return _get_client().presigned_upload_part_url(
            settings.MINIO_BUCKET, object_key, upload_id, part_number,
            expires=timedelta(seconds=seconds),
        )
    try:
        url = await _run_sync(_do)
    except (S3Error, AttributeError) as exc:
        raise MinioUnavailable(f"Presigned part URL gagal: {exc}") from exc
    return _swap_endpoint_for_public(url)


async def complete_multipart_upload(
    object_key: str,
    upload_id: str,
    parts: list[dict],
) -> None:
    if not settings.MINIO_ENABLED:
        raise MinioUnavailable("MinIO dinonaktifkan di environment ini")
    def _do() -> None:
        from minio.datatypes import Part

        _get_client().complete_multipart_upload(
            settings.MINIO_BUCKET, object_key, upload_id,
            [Part(p["PartNumber"], p["ETag"]) for p in parts],
        )
    try:
        await _run_sync(_do)
    except S3Error as exc:
        raise MinioUnavailable(f"Complete multipart gagal: {exc}") from exc


async def abort_multipart_upload(object_key: str, upload_id: str) -> None:
    if not settings.MINIO_ENABLED:
        return
    def _do() -> None:
        try:
            _get_client().abort_multipart_upload(settings.MINIO_BUCKET, object_key, upload_id)
        except S3Error as exc:
            logger.warning("Abort multipart gagal (%s): %s", object_key, exc)
    await _run_sync(_do)
