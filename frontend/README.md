# Frontend — Arsip Pintar

> Dokumentasi lengkap proyek (arsitektur, setup backend, SSO, Google Drive)
> ada di **[README.md](../README.md)**. Dokumen ini khusus sisi frontend:
> deploy, env, dan integrasi backend.

## Halaman pengaturan

| Halaman | Isi |
| --- | --- |
| `/settings` | Profil, kuota, API key, dan **Google Drive** (connect/disconnect akun Google + sinkronisasi dokumen). |
| `/admin/sso` | Konfigurasi SSO (env + override file). |
| `/admin/gdrive` | Konfigurasi OAuth Google Drive (Client ID/Secret, redirect URI, folder utama, job retry). |

## Google Drive di sisi frontend

Tombol **"Hubungkan Google Drive"** di `/settings` memanggil
`POST /api/auth/google/connect-ticket`, lalu browser diarahkan ke
`/api/auth/google/connect` (top-level navigation supaya cookie state bisa
dibuat) → halaman consent Google → callback backend menyimpan token →
browser kembali ke `/settings?google=...`.

Tanpa backend OAuth Client ID/Secret, halaman `/settings` menampilkan
panduan konfigurasi (redirect URI yang harus didaftarkan di Google Cloud
Console). Status konfigurasi diambil dari `GET /api/auth/google/authorize`.

---

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend updating the configuration to enable type-aware lint rules:

```js
export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...

      // Remove tseslint.configs.recommended and replace with this
      tseslint.configs.recommendedTypeChecked,
      // Alternatively, use this for stricter rules
      tseslint.configs.strictTypeChecked,
      // Optionally, add this for stylistic rules
      tseslint.configs.stylisticTypeChecked,

      // Other configs...
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

You can also install [eslint-plugin-react-x](https://npmx.dev/package/eslint-plugin-react-x) and [eslint-plugin-react-dom](https://npmx.dev/package/eslint-plugin-react-dom) for React-specific lint rules:

```js
// eslint.config.js
import reactX from 'eslint-plugin-react-x'
import reactDom from 'eslint-plugin-react-dom'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...
      // Enable lint rules for React
      reactX.configs['recommended-typescript'],
      // Enable lint rules for React DOM
      reactDom.configs.recommended,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

## Deploy tanpa BFF (FE statis + backend terpisah)

Frontend bisa di-host sebagai static site di Vercel / Netlify / Cloudflare Pages
sambil memanggil backend FastAPI langsung dari browser. **Tidak perlu BFF
atau reverse-proxy khusus** karena auth frontend pakai `Authorization: Bearer`
header (lihat `src/api/client.ts`) — bukan cookie otomatis.

### 1. Siapkan env FE

Set env variable berikut di platform hosting **saat build**:

```bash
VITE_ARSIP_API_URL=https://api.arsippintar.sinflab.my.id   # WAJIB untuk production
VITE_ARSIP_API_PREFIX=/api                                # opsional, default "/api"
```

Lihat file `src/api/config.ts` — kalau `VITE_ARSIP_API_URL` kosong saat build
production, console akan menampilkan error sehingga kelihatan di log deploy.

### 2. Whitelist origin FE di backend

Backend FastAPI baca `CORS_ORIGINS` dari env (lihat
`backend/app/core/config.py`). Set:

```bash
CORS_ORIGINS=https://arsippintar.sinflab.my.id,https://www.arsippintar.sinflab.my.id
```

> **Catatan CORS**: `allow_origins=["*"]` TIDAK kompatibel dengan
> `allow_credentials=True`. Karena FE mengirim token via `Authorization`
> header (bukan cookie), `allow_credentials` tidak wajib `True` — tapi
> whitelist origin eksplisit tetap lebih aman untuk produksi.

### 3. Pastikan MinIO URL bisa diakses browser

Presigned URL MinIO harus resolve dari browser. Set di backend `.env`:

```bash
MINIO_PUBLIC_ENDPOINT=minio.arsippintar.sinflab.my.id
MINIO_SECURE=true
```

Kalau MinIO hanya expose port internal, pratinjau PDF/gambar dari
halaman detail akan gagal memuat.

### 4. Build & deploy

```bash
npm install
npm run build           # hasil di dist/
```

Upload `dist/` ke Vercel / Netlify / Cloudflare Pages / S3+CloudFront.

### 5. Smoke-test production

1. Buka halaman login di domain FE publik.
2. Login → kalau 200 dan redirect ke `/dashboard`, CORS + auth sudah benar.
3. Buka `/dokumen`, drag-drop file → toaster kanan bawah harusnya
   menunjukkan progress (artinya upload sampai ke backend).
4. Klik baris dokumen → pratinjau PDF/gambar harus render (artinya
   presigned MinIO URL resolve dari browser).

### Troubleshooting

| Gejala                                          | Penyebab umum                                                              |
| ----------------------------------------------- | -------------------------------------------------------------------------- |
| CORS error di console                           | `CORS_ORIGINS` backend belum include origin FE                            |
| 401 setelah login sukses                        | BE & FE beda origin; cek `VITE_ARSIP_API_URL` benar                       |
| PDF preview blank                               | `MINIO_PUBLIC_ENDPOINT` tidak reachable dari browser                       |
| Drag-drop overlay tidak muncul                  | Browser bukan mode HTTPS atau event drag ke child window (cek console)     |
| `VITE_ARSIP_API_URL` kosong                     | Lupa set env saat build — lihat error merah di console                     |

### 6. Reverse-proxy Nginx di VPS (arsippintar.sinflab.my.id)

Karena FE & BE disajikan dari domain yang sama, tidak perlu CORS.
Pasang Nginx di VPS yang sama dengan FastAPI:

```nginx
server {
    listen 443 ssl http2;
    server_name arsippintar.sinflab.my.id;

    ssl_certificate     /etc/letsencrypt/live/arsippintar.sinflab.my.id/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/arsippintar.sinflab.my.id/privkey.pem;

    # FE statis (hasil `npm run build` → dist/)
    root /var/www/arsip-pintar-is/dist;
    index index.html;

    # SPA: fallback ke index.html untuk semua path FE
    location / {
        try_files $uri $uri/ /index.html;
    }

    # Backend FastAPI
    location /api/ {
        proxy_pass http://127.0.0.1:7000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;        # upload PDF besar
        proxy_request_buffering off;     # stream upload ke BE
        client_max_body_size 50m;
    }
}
```

Dengan setup ini, browser load `https://arsippintar.sinflab.my.id/`,
panggil `https://arsippintar.sinflab.my.id/api/auth/login`, dan Nginx forward
ke FastAPI `localhost:7000`. **Tidak ada CORS, tidak ada BFF, tidak ada
tunnel.** CORS_ORIGINS backend boleh tetap `*` atau `arsippintar.sinflab.my.id`.

## Mode Development (lokal)

Tidak perlu Nginx/tunnel. Cukup jalankan FastAPI di satu terminal dan Vite di terminal lain:

```bash
# Terminal 1 — backend
cd ../backend
uvicorn app.main:app --reload --port 7000

# Terminal 2 — frontend
npm run dev
# → http://localhost:3008
```

Saat `npm run dev`, **Vite proxy** otomatis me-forward semua request
`/api/*` ke `http://localhost:7000`. Browser panggil
`http://localhost:3008/api/auth/login`, Vite transparan forward ke
FastAPI. Tidak ada CORS karena dianggap origin yang sama.

File `.env.development` membiarkan `VITE_ARSIP_API_URL` kosong agar FE
pakai path relatif `/api`. Jangan set URL absolut di `.env.development`
karena akan skip proxy dan langsung hit backend.
