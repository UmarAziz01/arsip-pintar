# Panduan Docker — Arsip Pintar

Dokumen ini menjelaskan cara menjalankan **Arsip Pintar** (backend FastAPI +
frontend Vite/Nginx) sebagai container Docker lewat `docker-compose.yml`.

Database (Postgres) dan MinIO **tidak** di-compose di sini — diasumsikan
sudah tersedia di luar (managed / shared infra). Konfigurasi koneksinya
diisi lewat `.env.docker`.

---

## 1. Prasyarat

| Tool | Versi minimum | Cek |
|---|---|---|
| Docker Engine | 24.0+ | `docker --version` |
| Docker Compose | v2 (plugin) | `docker compose version` |
| RAM kosong | ≥ 4 GB | IndoBERT ONNX (~600 MB) + image build butuh headroom |

Tempatkan `model.onnx` & `model.onnx.data` di folder `./models/` di repo
**sebelum** build pertama kali — bind-mount dipakai saat runtime, tapi
kalau classifier gagal warm-up container backend akan tetap up (lihat log).

---

## 2. Struktur file yang relevan

```
arsip-pintar-is/
├── docker-compose.yml          # entrypoint utama
├── .env.docker.example         # template env (COPY → .env.docker)
├── .env.docker                 # ← Anda buat ini dari template
├── models/                     # bind-mount ke /app/models di container BE
│   ├── model.onnx
│   └── model.onnx.data
├── backend/
│   ├── Dockerfile              # multi-stage, runtime port = PORT_BE
│   ├── .dockerignore
│   └── app/ ...
└── frontend/
    ├── Dockerfile              # build Vite → dist, serve via nginx
    ├── nginx.conf.template     # di-render envsubst saat container start
    ├── docker-entrypoint.sh    # render nginx + exec
    └── .dockerignore
```

---

## 3. Setup env pertama kali

```bash
# Dari root repo
cp .env.docker.example .env.docker
$EDITOR .env.docker
```

Yang WAJIB diisi sebelum `up`:

| Variabel | Contoh | Keterangan |
|---|---|---|
| `JWT_SECRET_KEY` | random 32+ char | JWT signing key. Generate: `openssl rand -base64 48` |
| `ADMIN_EMAILS` | `admin@yourdomain.com` | Email yang boleh akses `/api/admin/*`. Comma-separated. |
| `DATABASE_URL` | `postgresql+asyncpg://user:pwd@db:5432/arsip` | Backend pakai driver asyncpg. |
| `DATABASE_URL_SYNC` | `postgresql://user:pwd@db:5432/arsip` | Dipakai Alembic (sync). |
| `MINIO_*` | endpoint, access/secret key, bucket | Storage object untuk file terkompresi. |
| `CORS_ORIGINS` | `http://localhost:3008` | Harus memuat origin FE yang dipakai user. |
| `FRONTEND_URL` | `http://localhost:3008` | Origin FE untuk validasi redirect SSO. Harus ada juga di `CORS_ORIGINS`. |

Yang boleh dibiarkan default (untuk coba-coba lokal):

```ini
PORT_BE=7000
PORT_FE=80
HOST_PORT_BE=7000
HOST_PORT_FE=3008
MINIO_SECURE=true
ARG_VITE_ARSIP_API_URL=/api          # FE bicara lewat reverse-proxy nginx
ARG_VITE_ADMIN_EMAILS=               # FE gating — kosongkan kalau BE yang mutlak
```

---

## 4. Build & run

### 4.1. Production-like (detached)

```bash
docker compose --env-file .env.docker up -d --build
```

Flags:
- `--env-file .env.docker` — eksplisit baca env. Bisa juga export `COMPOSE_ENV_FILES=.env.docker` di shell rc.
- `-d` — detached (background).
- `--build` — re-build image kalau source/Dockerfile berubah.

Output yang diharapkan:
```
[+] Running 3/3
 ✔ Network arsip-net       Created
 ✔ Container arsip-backend  Started
 ✔ Container arsip-frontend Started
```

### 4.2. Development dengan log live

```bash
docker compose --env-file .env.docker up --build
```

Ctrl+C untuk stop. Container di-remove kecuali pakai `-d`.

### 4.3. Cek status

```bash
docker compose ps
# NAME              STATUS          PORTS
# arsip-backend     Up (healthy)    0.0.0.0:7000->7000/tcp
# arsip-frontend    Up (healthy)    0.0.0.0:3008->80/tcp
```

Tunggu sampai **keduanya `healthy`** — frontend `depends_on` backend
dengan `condition: service_healthy`. Backend butuh ~15-30 detik untuk
warm-up IndoBERT (cek log).

---

## 5. Akses service

| Service | URL (default) | Catatan |
|---|---|---|
| Frontend (SPA) | `http://localhost:3008` | Port = `HOST_PORT_FE` |
| Backend API | `http://localhost:7000/api/...` | Port = `HOST_PORT_BE`. Lewat frontend nginx lebih disarankan. |
| Backend `/health` | `http://localhost:7000/health` | JSON `{status, database, minio}` |
| Frontend `/healthz` | `http://localhost:3008/healthz` | Nginx, return `ok`. |

Dari dalam container FE, backend diakses via hostname `backend` di
docker network `arsip-net` — tidak perlu expose BE ke publik untuk
reverse-proxy bekerja.

---

## 6. Cek log

```bash
# Semua service, follow
docker compose logs -f

# Hanya backend, 100 baris terakhir
docker compose logs --tail=100 backend

# Filter engine pipeline (OCR/klasifikasi)
docker compose logs backend | grep -E '\[EXT\]|engine|classifier'
```

---

## 7. Mengubah port

Semua port dikontrol lewat `.env.docker`:

```ini
PORT_BE=7000        # backend listen port di dalam container
HOST_PORT_BE=7000   # host port yang di-publish ke backend
PORT_FE=80          # frontend (nginx) listen port di dalam container
HOST_PORT_FE=3008   # host port yang di-publish ke frontend
```

Contoh konflik di host (port 7000 sudah dipakai):

```ini
HOST_PORT_BE=17000
HOST_PORT_FE=13008
```

Setelah edit:

```bash
docker compose --env-file .env.docker up -d    # recreate container, tidak rebuild image
```

> `BACKEND_PORT` di service FE otomatis mengikuti `PORT_BE` lewat
> variable substitution di compose — tidak perlu di-set manual.

---

## 8. Update model ONNX tanpa rebuild image

Folder `./models/` di-bind-mount ke `/app/models` di container backend.
Untuk ganti model:

```bash
# Ganti file di host
cp /path/to/model_baru.onnx ./models/model.onnx
cp /path/to/model_baru.onnx.data ./models/model.onnx.data

# Restart backend saja (supaya ONNX session di-reload)
docker compose restart backend
```

Atau lewat halaman Admin → Model Upload (kalau FE & BE sudah jalan) —
itu endpoint `/api/admin/models/onnx` yang sudah ada, jadi tidak perlu
manual replace.

---

## 9. Update dependency

### Backend (`requirements.txt` berubah)

```bash
docker compose build backend
docker compose up -d backend
```

### Frontend (`package.json` berubah atau kode FE)

```bash
docker compose build frontend
docker compose up -d frontend
```

### Keduanya

```bash
docker compose build
docker compose up -d
```

---

## 10. Bersih-bersih

```bash
# Stop container, HAPUS container (volume & image tetap)
docker compose down

# Stop + hapus container + network
docker compose down --remove-orphans

# Sekaligus hapus image
docker compose down --rmi all

# Hapus semua volume (HATI-HATI: ini akan hapus data persistent kalau ada)
docker compose down -v
```

---

## 11. Troubleshooting

### Frontend build sangat lama / hang di `apk add bash gettext`

Image `nginx:1.27-alpine` perlu install `bash` + `gettext` (untuk `envsubst`).
CDN default `dl-cdn.alpinelinux.org` (Fastly) bisa **hang >50 menit** saat
handshake dari network ini. Backend mungkin sudah cached, FE masih harus
pull Alpine index.

Fix sudah dipasang: FE Dockerfile default ke mirror `https://kebo.pens.ac.id/alpine`
(PENS Surabaya). Override via `.env.docker`:

```ini
APK_MIRROR=https://mirror.its.ac.id/alpine   # atau kartolo/etc
```

Lalu:

```bash
# WAJIB cancel build lama yang masih nunggu Alpine CDN
docker compose down
docker builder prune -af   # bersihkan failed cache

docker compose --env-file .env.docker up -d --build
```

### Backend build gagal: "Failed to fetch ... Connection timed out"

Image `python:3.12-slim` saat ini berbasis Debian 13 (Trixie). Mirror
default `deb.debian.org` pakai Fastly CDN, dari network tertentu sering
**timeout/404 intermiten** saat `apt-get update` (terutama di region
Indonesia). Fix: override mirror di `.env.docker`:

```ini
APT_MIRROR=https://kartolo.sby.datautama.net.id/debian   # Surabaya (default)
# atau
APT_MIRROR=https://mirror.its.ac.id/debian               # ITS Surabaya
```

Lalu rebuild:

```bash
docker compose build backend
```

Kalau masih gagal, tambah retries (sudah ada 5× di Dockerfile) atau
jalankan manual untuk debug:

```bash
docker build --build-arg APT_MIRROR=https://kartolo.sby.datautama.net.id/debian \
    --progress=plain -t arsip-pintar/backend:debug ./backend
```

### Backend `unhealthy` / `database: error`

DB host tidak reachable dari container. Cek:

```bash
docker compose exec backend curl -v telnet://<db-host>:5432 2>&1 | head
```

Kalau DB ada di host yang sama dengan docker (laptop dev), tambahkan
`extra_hosts` di `docker-compose.yml`:

```yaml
services:
  backend:
    extra_hosts:
      - "host.docker.internal:host-gateway"
    # ...
```

Lalu `DATABASE_URL` pakai hostname `host.docker.internal`:
`postgresql+asyncpg://user:pwd@host.docker.internal:5432/dbname`.

### Backend `minio: error`

Endpoint/credential MinIO salah. Cek dari dalam container:

```bash
docker compose exec backend python -c "
import asyncio
from app.core.minio import ensure_bucket
asyncio.run(ensure_bucket())
"
```

### Frontend stuck di build ("vite build" lama)

Biasanya karena `node_modules` cache lokal terbawa ke build context.
Pastikan `frontend/.dockerignore` ada (lihat §2). Untuk paksa re-build
tanpa cache:

```bash
docker compose build --no-cache frontend
```

### Upload dari extension dapat 524 (timeout)

Sudah ada watchdog 25s di backend (`PIPELINE_TIMEOUT_SECONDS` di
`backend/app/core/archive_engine.py`). Kalau tetap dapat 524:

1. Cek log backend saat upload — cari `Engine pipeline timeout`.
2. Kalau frequent, naikkan timeout backend (perlu re-deploy image BE).
3. Cek apakah MinIO reachable dari container BE (lambat upload = timeout).
4. Pastikan Cloudflare/nginx di depan tidak memotong di < 30s.

### Port host bentrok

Edit `HOST_PORT_BE` / `HOST_PORT_FE` di `.env.docker` lalu `up -d`.

### Image FE size besar (>200 MB)

Build Vite harusnya ~5-15 MB. Cek:

```bash
docker images arsip-pintar/frontend
docker history arsip-pintar/frontend --no-trunc
```

Penyebab umum: `node_modules` lokal ter-COPY karena `.dockerignore`
frontend hilang.

---

## 12. Login SSO (OIDC)

Arsip Pintar mendukung login **email + password** (selalu ada) dan
**tombol SSO** (opsional, memakai OIDC Authorization Code + PKCE).

### 12.1. Konfigurasi

Ada dua lapis konfigurasi:

| Lapis | Sumber | Diubah lewat |
|---|---|---|
| Baseline | Environment variable `SSO_*` | edit `.env.docker` + restart |
| Override | File JSON `arsip-config:/app/config/sso_config.json` | UI admin `/admin/sso` |

Nilai efektif = **override file menang** atas env. Override disimpan di
volume `arsip-config` jadi tetap ada setelah `docker compose down`.

### 12.2. Environment variable

```bash
SSO_ENABLED=true
SSO_CLIENT_ID=<client-id-provider>
SSO_CLIENT_SECRET=<client-secret-provider>
SSO_AUTHORIZE_URL=https://provider.example.com/authorize
SSO_TOKEN_URL=https://provider.example.com/token
SSO_USERINFO_URL=https://provider.example.com/userinfo
# Harus sama persis dengan callback yang didaftarkan di provider:
SSO_REDIRECT_URI=https://arsippintar.sinflab.my.id/api/auth/sso/callback
SSO_SCOPES=openid email profile
# Domain yang boleh auto-register. Kosong = semua domain diterima.
SSO_ALLOWED_DOMAINS=
SSO_BUTTON_LABEL=Login dengan SSO
SSO_AUTO_REGISTER=true
```

> `SSO_REDIRECT_URI` adalah callback **backend** (`/api/auth/sso/callback`),
> bukan halaman frontend. Daftarkan URL itu di provider SSO.

### 12.3. Lewat UI admin

1. Login sebagai admin → menu **SSO Settings** (atau `/admin/sso`).
2. Isi Client ID / Secret / endpoint provider, aktifkan **Enabled**.
3. Simpan. Tombol SSO langsung muncul di halaman login dan halaman daftar
   tanpa restart.

Menu **Reset ke env** menghapus file override sehingga konfigurasi kembali
ke nilai environment variable.

### 12.4. Auto-register & password

User yang login lewat SSO dan belum punya akun lokal dibuat otomatis dengan
kuota default. Password-nya acak dan tidak pernah ditampilkan — login
email/password tetap bisa dipakai setelah admin mengatur password lewat
panel `/admin/users` → Reset Password.

Kalau **Auto-register** dimatikan, email yang belum punya akun lokal akan
ditolak (403). Buat dulu user-nya di `/admin/users`, atau nyalakan lagi
auto-register.

## 13. Google Drive (mirror dokumen per-user)

Setiap dokumen yang tersimpan di MinIO **ikut disalin** ke Google Drive
milik user tersebut:

```
My Drive / Arsip Pintar / KRS / <nama file>
My Drive / Arsip Pintar / KHS / <nama file>
My Drive / Arsip Pintar / Transkrip / <nama file>
My Drive / Arsip Pintar / Sertifikat / <nama file>
```

Folder utama dan subfolder dibuat otomatis saat dokumen pertama dikirim.
Kalau label final dokumen diganti, file-nya ikut dipindah ke folder yang
sesuai. Dokumen yang dihapus juga dibuang dari Drive.

### 13.1. Kenapa bukan API key

Google Drive API **tidak bisa menulis file memakai API key** — API key
hanya berlaku untuk akses data publik. Supaya file benar-benar masuk ke
Drive milik user, dipakai **OAuth 2.0 Authorization Code** per-user: user
klik "Hubungkan Google Drive" di halaman **Pengaturan**, menyetujui di
Google, lalu refresh token-nya disimpan (terenkripsi) di database.

### 13.2. Setup Google Cloud Console

1. Buat project → aktifkan **Google Drive API**.
2. **APIs & Services → Credentials → Create Credentials → OAuth client ID**
   → tipe **Web application**.
3. **Authorized redirect URI** (harus persis):
   `https://arsippintar.sinflab.my.id/api/auth/google/callback`
4. Salin **Client ID** dan **Client secret**, lalu isikan di halaman
   **Admin → Google Drive** (lihat 13.4).

### 13.3. Environment variable

Nilai di bawah adalah **baseline**. Admin bisa menimpanya lewat halaman
**Admin → Google Drive** tanpa restart — file override
(`/app/config/gdrive_config.json`, di volume `arsip-config`) menang atas env.

```bash
GOOGLE_DRIVE_ENABLED=true
# API key project (opsional) — hanya untuk checking konfigurasi project.
# Google TIDAK mengizinkan menulis file ke Drive memakai API key.
GOOGLE_API_KEY=<api-key-project>
GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<client-secret>
# Callback BACKEND — samakan dengan yang didaftarkan di Google Cloud Console.
GOOGLE_REDIRECT_URI=https://arsippintar.sinflab.my.id/api/auth/google/callback
GOOGLE_SCOPES=https://www.googleapis.com/auth/drive.file
GOOGLE_DRIVE_ROOT_FOLDER=Arsip Pintar
GOOGLE_DRIVE_MIRROR_ENABLED=true
# Interval job retry sinkronisasi (detik). 0 = matikan job.
GOOGLE_DRIVE_RETRY_INTERVAL_SECONDS=900
```

> Scope `drive.file` = aplikasi hanya boleh mengakses file yang dibuat
> aplikasi sendiri di Drive user tersebut.

### 13.4. Isi lewat UI admin

Admin → **Google Drive**:

| Field | Keterangan |
| --- | --- |
| Client ID / Client Secret | Dari Google Cloud Console. Secret disimpan **terenkripsi** di `gdrive_config.json`. |
| Redirect URI | Harus sama persis dengan *Authorized redirect URI*. |
| API key project | Opsional, hanya checking konfigurasi. |
| Folder utama | Default `Arsip Pintar`. |

Endpoint yang dipakai:

| Method | Path | Fungsi |
| --- | --- | --- |
| `GET` | `/api/admin/gdrive/config` | Konfigurasi efektif + provenance. |
| `PATCH` | `/api/admin/gdrive/config` | Simpan override (field tidak dikirim tidak berubah). |
| `DELETE` | `/api/admin/gdrive/config` | Hapus override, kembali ke nilai env. |
| `GET` | `/api/auth/google/authorize` | Health-check + URL consent (user login). |

### 13.5. Migrasi database

Feature ini memakai 3 tabel baru (`google_drive_tokens`,
`google_drive_folders`, `google_drive_files`). Jalankan migrasi sebelum
menyalakan fiturnya:

```bash
docker compose --env-file .env.docker exec backend alembic upgrade head
```

### 13.6. Pakai

1. User login → **Pengaturan** → bagian **Google Drive** → **Hubungkan
   Google Drive**.
2. Setujui permintaan izin di halaman Google (pakai akun Google-nya sendiri).
3. Dokumen baru otomatis tersalin. Untuk dokumen lama, tekan
   **Sinkronkan**.

### 13.7. Kapan file masuk ke Drive

| Pemicu | Perilaku |
| --- | --- |
| Upload dokumen | Langsung di-*mirror* (background task), tidak perlu sinkron manual. |
| Ubah/approve label | File di Drive ikut dipindah ke folder label baru. |
| Hapus dokumen | Salinan di Drive dibuang ke sampah. |
| Job retry (default 15 menit) | Menyalin ulang dokumen yang `PENDING`/`FAILED` atau belum punya record — mis. worker restart atau user baru connect. |

Upload ke Google Drive dilakukan **dari server** (backend), memakai OAuth
token user tersebut — bandwidth yang dipakai adalah egress server, bukan
perangkat user. User hanya mengunggah ke MinIO satu kali.

## 14. Catatan produksi

1. **HTTPS termination** — compose ini serve HTTP. Untuk prod, taruh
   Cloudflare / nginx-proxy di depan dan propagasi `X-Forwarded-Proto`
   (sudah didukung nginx.conf FE). Backend listen di belakang private
   network — tidak perlu expose BE ke internet publik.
2. **Secrets** — `.env.docker` jangan di-commit. Pakai Docker secrets
   atau vault kalau deploy ke Kubernetes / Swarm.
3. **Persistent storage** — folder `./models/` di-host boleh di-bind ke
   Docker volume supaya persist across `compose down`. Contoh:
   ```yaml
   volumes:
     - arsip-models:/app/models:ro
   volumes:
     arsip-models:
   ```
4. **Resource limit** — tambahkan `deploy.resources` di compose kalau
   deploy ke Swarm / Kubernetes.
5. **Logging** — default json-file driver. Untuk aggregated logs pakai
   `logging.driver: "json-file"` + `logging.options` atau driver
   external (Loki / Fluentd).
