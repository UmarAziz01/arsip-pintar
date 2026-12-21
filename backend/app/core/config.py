from __future__ import annotations

from typing import Annotated, List

from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from pydantic import field_validator

class Settings(BaseSettings):
    PROJECT_NAME: str = "Arsip Pintar"
    DEBUG: bool = True
    PORT_BE: int = 7000
    FRONTEND_URL: str = "http://localhost:5173"

    DATABASE_URL: str
    DATABASE_URL_SYNC: str

    # ── JWT untuk web (PRD F-AUTH-02) ─────────────────────────────────────
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRES_MIN: int = 60 * 24   # 1 hari
    JWT_REFRESH_TOKEN_EXPIRES_MIN: int = 60 * 24 * 7  # 7 hari

    # ── OPA (authorization) ───────────────────────────────────────────────
    OPA_URL: str = "http://75.75.75.50:8181"

    # ── Admin gate (env-driven) ───────────────────────────────────────────
    # Daftar email yang boleh akses endpoint /api/admin/*. Dikirim dari
    # environment variable ADMIN_EMAILS (comma-separated). Tidak pakai kolom
    # DB sehingga tidak perlu migrasi — cukup set env saat deploy.
    #
    # ``NoDecode`` memberitahu pydantic-settings untuk tidak JSON-decode
    # nilai ini dari env (yang terjadi otomatis untuk tipe List). Tanpa
    # ``NoDecode``, ``"a@b,c@d"`` akan dianggap invalid JSON. Validator
    # ``mode="before"`` kita parse string comma-separated menjadi list.
    ADMIN_EMAILS: Annotated[List[str], NoDecode] = []

    # ── SSO / OIDC (Authorization Code + PKCE) ───────────────────────────
    # Baseline dari environment variable. Admin boleh override lewat file
    # JSON di disk (lihat ``app/core/sso.py``) — jadi tidak perlu restart
    # container saat konfigurasi SSO diubah dari UI admin.
    #
    # Domain yang boleh auto-register. Kosong = semua domain diterima
    # (default, mengikuti keputusan produk). Isi = hanya email dengan
    # domain ini yang boleh dibuat otomatis.
    SSO_ENABLED: bool = False
    SSO_CLIENT_ID: str = ""
    SSO_CLIENT_SECRET: str = ""
    SSO_AUTHORIZE_URL: str = ""
    SSO_TOKEN_URL: str = ""
    SSO_USERINFO_URL: str = ""
    # Callback milik BACKEND — harus sama persis dengan yang didaftarkan
    # di provider SSO. Callback milik frontend dikirim via query param
    # ``redirect_uri`` dan divalidasi terhadap origin FE yang diizinkan.
    SSO_REDIRECT_URI: str = ""
    SSO_SCOPES: str = "openid email profile"
    SSO_ALLOWED_DOMAINS: Annotated[List[str], NoDecode] = []
    SSO_BUTTON_LABEL: str = "Login dengan SSO"
    # Lokasi file override JSON (relatif ke working directory backend).
    SSO_CONFIG_FILE: str = "config/sso_config.json"
    # Auto-register user baru saat login SSO pertama.
    SSO_AUTO_REGISTER: bool = True

    # ── Keycloak (OIDC) ──────────────────────────────────────────────────
    # Cara cepat setup SSO Keycloak: isi KEYCLOAK_URL + KEYCLOAK_REALM +
    # KEYCLOAK_CLIENT_ID (+ secret untuk confidential client), lalu endpoint
    # authorize/token/userinfo diturunkan otomatis oleh ``app/core/sso.py``.
    #
    # Nilai SSO_* di atas tetap menang kalau diisi eksplisit — jadi file ini
    # hanya jadi shortcut, bukan sumber tunggal.
    KEYCLOAK_URL: str = ""
    KEYCLOAK_REALM: str = ""
    KEYCLOAK_CLIENT_ID: str = ""
    KEYCLOAK_CLIENT_SECRET: str = ""
    # Client yang dipakai untuk Authorization Code + PKCE. Kalau kosong,
    # memakai KEYCLOAK_CLIENT_ID.
    KEYCLOAK_AUTHZ_CLIENT_ID: str = ""

    # ── Google Drive (mirror dokumen per-user) ─────────────────────────────
    # Setiap user connect Google Drive-nya sendiri (OAuth2 Authorization
    # Code, scope drive.file). Dokumen yang tersimpan di MinIO ikut di-copy
    # ke Drive user tersebut: <root>/<label klasifikasi>/<file>.
    GOOGLE_DRIVE_ENABLED: bool = False
    # API key project Google Cloud (akun developer). Dipakai untuk health-check:
    # memverifikasi key valid & Drive API aktif di project tersebut.
    # Catatan: Google Drive API TIDAK menerima API key untuk menulis file —
    # penulisan tetap lewat OAuth2 di bawah.
    GOOGLE_API_KEY: str = ""
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    # Callback milik BACKEND — harus sama persis dengan yang didaftarkan di
    # Google Cloud Console (Authorized redirect URI).
    GOOGLE_REDIRECT_URI: str = ""
    GOOGLE_SCOPES: str = "https://www.googleapis.com/auth/drive.file"
    # Folder utama di Drive user. Di dalamnya dibuat 4 subfolder label.
    GOOGLE_DRIVE_ROOT_FOLDER: str = "Arsip Pintar"
    # Master switch mirroring — matikan kalau hanya mau feature connect.
    GOOGLE_DRIVE_MIRROR_ENABLED: bool = True
    # Lokasi file override JSON (relatif ke working directory backend).
    # Diisi admin lewat UI "/admin/gdrive/config"; efektif: env << file.
    GOOGLE_DRIVE_CONFIG_FILE: str = "config/gdrive_config.json"
    # Interval job retry sinkronisasi Google Drive (detik). 0 = matikan job.
    GOOGLE_DRIVE_RETRY_INTERVAL_SECONDS: int = 900

    @field_validator("ADMIN_EMAILS", "SSO_ALLOWED_DOMAINS", mode="before")
    @classmethod
    def _parse_csv_list(cls, v):
        if v is None or v == "":
            return []
        if isinstance(v, str):
            return [s.strip().lower() for s in v.split(",") if s.strip()]
        if isinstance(v, list):
            return [str(s).strip().lower() for s in v if str(s).strip()]
        return v

    # ── CORS ──────────────────────────────────────────────────────────────
    CORS_ORIGINS: str = "*"

    # ── SMTP ──────────────────────────────────────────────────────────────
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SMTP_SECURE: bool = False
    SMTP_FROM_NAME: str = "Arsip Pintar"
    SMTP_FROM_EMAIL: str = ""
    SMTP_REPLY_TO_NAME: str = "Arsip Pintar"
    SMTP_MAIL_TEST_TO: str = ""

    # ── Arsip Pintar: MinIO / S3 ───────────────────────────────────────────
    MINIO_ENABLED: bool = True
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_PUBLIC_ENDPOINT: str = ""  # kosong = pakai MINIO_ENDPOINT
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET: str = "arsip-pintar"
    MINIO_SECURE: bool = False
    MINIO_REGION: str = "us-east-1"
    # Masa berlaku presigned URL (detik). PRD NFR #3: 60 detik.
    PRESIGNED_EXPIRES_SECONDS: int = 60

    # ── Arsip Pintar: Batasan upload (sesuai PRD NFR #1: 10 MB per file) ──
    MAX_FILE_SIZE_BYTES: int = 10 * 1024 * 1024
    MAX_FOLDER_TOTAL_BYTES: int = 50 * 1024 * 1024
    MAX_FILES_PER_UPLOAD: int = 500
    PART_SIZE: int = 5 * 1024 * 1024
    DEFAULT_STORAGE_QUOTA_BYTES: int = 15 * 1024 * 1024 * 1024  # 15 GB

    # ── Arsip Pintar: OCR & Klasifikasi IndoBERT ──────────────────────────
    MODELS_FOLDER: str = "../models"
    OCR_LANG: str = "ind+eng"
    OCR_MIN_TEXT_LENGTH: int = 12
    CLASSIFIER_CONFIDENCE_THRESHOLD: float = 0.55
    CLASSIFIER_MODEL_FILE: str = "model.onnx"
    CLASSIFIER_MAX_CHARS: int = 2000  # truncate teks sebelum masuk model

    # ── Admin: batas upload file model ONNX (override 10 MB NFR untuk
    #    endpoint /api/admin/models/onnx — model.onnx.data bisa ~500 MB) ─
    MAX_MODEL_FILE_BYTES: int = 700 * 1024 * 1024  # 700 MB headroom

    @property
    def cors_origin_list(self) -> list[str]:
        if not self.CORS_ORIGINS or self.CORS_ORIGINS == "*":
            return ["*"]
        return [origin.strip().rstrip("/") for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def minio_public_endpoint(self) -> str:
        return self.MINIO_PUBLIC_ENDPOINT.strip() or self.MINIO_ENDPOINT

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
