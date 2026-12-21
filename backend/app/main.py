"""Arsip Pintar — entrypoint FastAPI.

Modul yang dipasang:
- /api/...       → dokumen.router (auth, upload, CRUD, search, dashboard, label, tag)
- /health        → cek DB + MinIO
"""

from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependencies import get_db
from app.common.exceptions import register_exception_handlers
from app.core.classifier import warmup, get_model_health
from app.core.config import settings
from app.core.minio import ensure_bucket
from app.modules.dokumen.router import router as dokumen_router
from app.modules.admin.router import router as admin_router
from app.modules.sso.router import router as sso_router
from app.modules.gdrive import jobs as gdrive_jobs
from app.modules.gdrive.router import router as gdrive_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-load model IndoBERT ke RAM & pastikan bucket MinIO ada."""
    if settings.MINIO_ENABLED:
        try:
            await ensure_bucket()
        except Exception:
            logger.exception("Gagal ensure_bucket MinIO saat startup")
    try:
        warmup()
    except Exception:
        logger.exception("warmup classifier gagal, request berikutnya akan coba lagi")

    # Job retry sinkronisasi Google Drive (dokumen yang belum tercermin).
    gdrive_jobs.start(settings.GOOGLE_DRIVE_RETRY_INTERVAL_SECONDS)
    try:
        yield
    finally:
        await gdrive_jobs.stop()


app = FastAPI(title=settings.PROJECT_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)

app.include_router(dokumen_router, prefix="/api")
# SSO memakai prefix "/api" yang sama dengan dokumen router.
app.include_router(sso_router, prefix="/api")
# Google Drive (per-user OAuth2 + mirror dokumen).
app.include_router(gdrive_router, prefix="/api")
# admin_router sudah prefix "/api/admin" — tidak boleh di-prefix lagi.
app.include_router(admin_router)


@app.get("/")
async def root():
    return {"status": "online", "service": settings.PROJECT_NAME}


@app.get("/health", tags=["Health"])
async def health_check(db: AsyncSession = Depends(get_db)):
    model_info = get_model_health()
    health = {
        "status": "healthy", 
        "model": model_info,
        "database": "unhealthy", 
        "minio": "unhealthy"
        }

    try:
        await db.execute(text("SELECT 1"))
        health["database"] = "connected"
    except Exception as exc:
        health["database"] = f"error: {exc}"
        health["status"] = "unhealthy"

    if settings.MINIO_ENABLED:
        try:
            await ensure_bucket()
            health["minio"] = "connected"
        except Exception as exc:
            health["minio"] = f"error: {exc}"
            health["status"] = "unhealthy"
    else:
        health["minio"] = "disabled"

    if not model_info["onnx_loaded"] and health["status"] == "healthy":
        health["status"] = "degraded"

    http_code = status.HTTP_200_OK if health["status"] == "healthy" else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=http_code, content=health)
