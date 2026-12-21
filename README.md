# Arsip Pintar IS

Platform manajemen dokumen akademik: unggah dokumen (KRS, KHS, Transkrip,
Sertifikat) → OCR → klasifikasi otomatis (IndoBERT) → kompresi → simpan ke
MinIO, plus **SSO (Keycloak/OIDC)** dan **mirror otomatis ke Google Drive
milik user**.

---

## 1. Arsitektur

```
┌─────────────┐        ┌────────────────────────────────────────┐
│  Frontend   │  REST  │  Backend (FastAPI)                     │
│ React + Vite│───────▶│  • OCR (Tesseract) + IndoBERT (RAM)     │
│  JWT bearer │        │  • kompresi di RAM → MinIO (S3)          │
└─────────────┘        │  • PostgreSQL (metadata + tsvector)      │
                       │  • SSO / OIDC (Keycloak)                 │
┌─────────────┐        │  • Google Drive OAuth2 per-user         │
│  Ekstensi   │ API key│  • job retry sinkronisasi Drive         │
│  Browser    │───────▶└───────────────┬────────────────────────┘
└─────────────┘                        │
                        ┌──────────────┴───────────────┐
                        ▼                              ▼
                 PostgreSQL + MinIO          Google Drive (akun user)
```

| Komponen | Teknologi |
| --- | --- |
| Backend | Python 3.12, FastAPI, SQLAlchemy (async), Alembic |
| Database | PostgreSQL (pencarian full-text via `tsvector`) |
| Object storage | MinIO (S3-compatible) |
| Klasifikasi | IndoBERT (ONNX, pre-load di RAM) |
| OCR | Tesseract |
| Frontend | React 19, TypeScript, Vite, TanStack Query |
| Auth | JWT (web) + API key (ekstensi) + SSO OIDC (Keycloak) |

Struktur direktori:

```
backend/    app/core        konfigurasi, klien Google, keamanan, AI
            app/modules     auth, dokumen, admin, sso, gdrive
            alembic         migrasi database
            tests           pytest
frontend/   src/api         axios client, hooks TanStack Query
            src/pages       halaman (beranda, dokumen, pengaturan, admin)
extensions/ ekstensi browser (capture dokumen otomatis)
```

## 2. Menjalankan

```bash
#/container
cp .env.docker.example .env.docker   # isi kredensial
docker compose --env-file .env.docker up -d
docker compose --env-file .env.docker exec backend alembic upgrade head
```

Detail lengkap (env, volume, nginx, CORS, HTTPS) ada di **[DOCKER.md](DOCKER.md)**.

Lokal (dev):

```bash
cd backend  && uvicorn app.main:app --reload --port 7000
cd frontend && npm run dev     # http://localhost:3008
```

Test:

```bash
cd backend  && ./venv/bin/python -m pytest -q
cd frontend && npm run build
```

## 3. Login SSO (Keycloak / OIDC)

1. Di Keycloak buat client (web) untuk aplikasi ini.
2. Isi `SSO_ENABLED`, `KEYCLOAK_URL`, `KEYCLOAK_REALM`, `KEYCLOAK_CLIENT_ID`
   (dan secret untuk confidential client). Endpoint authorize/token/userinfo
   diturunkan otomatis dari URL + realm.
3. Callback backend didaftarkan di provider:
   `https://arsippintar.sinflab.my.id/api/auth/sso/callback`.

Nilai env bisa ditimpa admin lewat **Admin → SSO Settings** (tanpa restart) —
file override disimpan di `config/sso_config.json` (volume `arsip-config`).

## 4. Google Drive (mirror dokumen per-user)

Setiap dokumen yang tersimpan di MinIO **ikut disalin** ke Google Drive
milik user yang mengunggah:

```
My Drive / Arsip Pintar / KRS / <nama file>
My Drive / Arsip Pintar / KHS / <nama file>
My Drive / Arsip Pintar / Transkrip / <nama file>
My Drive / Arsip Pintar / Sertifikat / <nama file>
```

Folder dibuat otomatis; saat label dokumen diganti, file ikut dipindah;
saat dokumen dihapus, salinannya dibuang.

### 4.1. Yang dibutuhkan admin

1. Google Cloud Console → project → aktifkan **Google Drive API**.
2. **Credentials → Create Credentials → OAuth client ID** → tipe
   **Web application**.
3. Tambahkan **Authorized redirect URI** (harus persis):
   `https://arsippintar.sinflab.my.id/api/auth/google/callback`
   (dev: `http://localhost:7000/api/auth/google/callback`).
4. Salin **Client ID** + **Client Secret** → **Admin → Google Drive**.
   Secret disimpan terenkripsi di `config/gdrive_config.json`.

> **API key bukan untuk menulis file.** Google Drive API menolak operasi
> tulis dengan API key (`401 API keys are not supported by this API`).
> API key project hanya dipakai sebagai checking konfigurasi (key valid? Drive
> API aktif di project itu?). Penulisan tetap lewat OAuth2.

### 4.2. Alur tiap user

1. Login → **Pengaturan** → bagian **Google Drive** → **Hubungkan Google
   Drive**.
2. User menyetujui di halaman Google **dengan akun Google-nya sendiri**.
3. Refresh token user disimpan (terenkripsi) di database; dokumen user itu
   saja yang masuk ke Drive-nya. Tidak ada dokumen user lain yang tersentuh.

### 4.3. Kapan file masuk ke Drive

| Pemicu | Perilaku |
| --- | --- |
| Upload dokumen | Langsung di-*mirror* di background task. |
| Ubah/approve label | File dipindah ke folder label baru. |
| Hapus dokumen | Salinan dibuang ke sampah Drive. |
| Job retry (default 15 menit) | Menyalin ulang dokumen `PENDING`/`FAILED` atau yang belum punya record. |

Upload ke Google Drive dilakukan **dari server** memakai OAuth token user —
bandwidth yang ditanggung adalah egress server, bukan perangkat user.

### 4.4. Konfigurasi

```bash
GOOGLE_DRIVE_ENABLED=true
GOOGLE_API_KEY=<api-key-project>        # opsional, hanya checking
GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<client-secret>
GOOGLE_REDIRECT_URI=https://arsippintar.sinflab.my.id/api/auth/google/callback
GOOGLE_SCOPES=https://www.googleapis.com/auth/drive.file
GOOGLE_DRIVE_ROOT_FOLDER=Arsip Pintar
GOOGLE_DRIVE_MIRROR_ENABLED=true
GOOGLE_DRIVE_RETRY_INTERVAL_SECONDS=900 # 0 = matikan job retry
```

Semua nilai ini bisa ditimpa lewat **Admin → Google Drive** tanpa restart
(env << file override). Endpoint: `GET/PATCH/DELETE /api/admin/gdrive/config`.

### 4.5. Endpoint

| Method | Path | Fungsi |
| --- | --- | --- |
| `GET` | `/api/auth/google/status` | Status koneksi user yang login. |
| `POST` | `/api/auth/google/connect-ticket` | Tiket sekali-pakai untuk mulai OAuth. |
| `GET` | `/api/auth/google/connect` | Redirect ke halaman consent Google. |
| `GET` | `/api/auth/google/callback` | Callback dari Google → simpan token. |
| `GET` | `/api/auth/google/authorize` | Health-check + URL consent. |
| `POST` | `/api/auth/google/sync` | Sinkronkan dokumen lama. |
| `DELETE` | `/api/auth/google/disconnect` | Putuskan akun Google. |
| `GET/PATCH/DELETE` | `/api/admin/gdrive/config` | Konfigurasi (admin). |

## 5. Database

Tabel utama: `users_arsip`, `dokumen`, `labels`, `metadata_ocr_ai`,
`api_keys`, `dokumen_tags`, `tag`. Integrasi Google Drive menambah 3 tabel:
`google_drive_tokens`, `google_drive_folders`, `google_drive_files`.

```bash
docker compose --env-file .env.docker exec backend alembic upgrade head
```

## 6. Dokumentasi lain

- **[DOCKER.md](DOCKER.md)** — panduan deployment lengkap.
- **[catatan-prd.md](catatan-prd.md)** — PRD & spesifikasi fitur.
- **[frontend/README.md](frontend/README.md)** — deploy FE statis, CORS, nginx.
