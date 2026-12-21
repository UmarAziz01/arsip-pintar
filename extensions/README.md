# Arsip Pintar — Browser Extension

Chrome extension (Manifest V3) untuk **zero-click archiving** dokumen
akademik. Setiap file yang Anda unduh dari Chrome (PDF, gambar scan
KRS/KHS/Sertifikat/Transkrip) secara otomatis di-upload ke server Arsip
Pintar, dijalankan OCR + klasifikasi IndoBERT, dan disimpan rapi —
tanpa klik tambahan.

Dokumen juga bisa diarsipkan **langsung dari URL** tanpa mengunduhnya
dulu: klik-kanan link → "Simpan ke Arsip Pintar", ketik `arsip <url>` di
address bar, atau tempel URL di popup extension.

> **Catatan**: file yang AI klasifikasikan sebagai non-akademik **diabaikan
> secara diam-diam** (PRD F-UPL-02: silent ignore). Anda tidak akan
> terganggu oleh unduhan film, musik, atau gambar random.

> **Catatan**: file installer/executable (`.exe`, `.msi`, `.apk`, `.dll`,
> `.sh`, `.zip`, dll.) **tidak pernah dibaca** — request-nya ditolak
> diam-diam sebelum unduhan dimulai, baik di sisi extension maupun server.

## Fitur v1.2

| Fitur                     | Deskripsi                                                                 |
| ------------------------- | ------------------------------------------------------------------------- |
| **Antrean offline**       | Upload yang gagal karena koneksi putus disimpan di IndexedDB dan dikirim ulang otomatis tiap menit. Badge ikon Extension menampilkan jumlah file tertahan. |
| **Deteksi duplikat**      | Setiap file di-hash (SHA-256). File identik tidak pernah ter-upload dua kali — mesmo kalau diunduh ulang dari portal berbeda. |
| **Pemindai halaman**      | Konten script memindai DOM dan menampilkan tombol **“⤓ Simpan ke Arsip Pintar”** tepat di samping link/gambar kandidat (ala Google Drive “Save to Drive”), plus panel daftar kandidat. |
| **Aturan domain**         | Daftar putih / daftar blokir per domain. Konten dari domain yang diblokir **tidak pernah dibaca**. |
| **Upload massal**         | Pilih beberapa PDF/gambar sekaligus dari popup, dengan progres per file. |
| **Antrian perlu tinjauan**| Menampilkan dokumen `PERLU_TINJAUAN` dari server + kuota penyimpanan. Konfirmasi label dilakukan di web app (butuh login, bukan API key). |
| **Shortcut keyboard**     | `Ctrl+Shift+A` arsipkan tab aktif · `Ctrl+Shift+S` pindai halaman · `Ctrl+Shift+U` kirim ulang antrean. |
| **Notifikasi dengan tombol** | Tombol **Buka** / **Tinjau** pada notifikasi OS. |

Semua fitur ini **tidak menambah permission Chrome baru** — permission set
tetap sama seperti v1.1.

## Arsitektur Singkat

```
┌─────────────┐ download event /    ┌──────────────────────┐
│   Chrome    │ ──────────────────► │  background.js (SW)  │
│  download   │ klik-kanan / URL   │  - filter MIME/ext   │
│   engine    │ hover / panel      │  - aturan domain     │
└─────────────┘                     │  - dedupe (SHA-256)  │
                                    │  - fetch → Blob      │
                                    │  - antrean offline   │
                                    └──────────┬───────────┘
                                               │ FormData POST
                                               ▼
                                    ┌──────────────────────┐
                                    │  POST /api/dokumen/  │
                                    │  extension-upload    │
                                    │  (Bearer <API_KEY>)  │
                                    └──────────┬───────────┘
                                               │
                                               ▼
                                    ┌──────────────────────┐
                                    │  RAM-First Engine    │
                                    │  1. Hold in RAM      │
                                    │  2. OCR Tesseract     │
                                    │  3. IndoBERT classify │
                                    │  4. Reject or store   │
                                    └──────────────────────┘
```

Lihat `catatan.md` di root repo untuk PRD lengkap.

## Struktur Direktori

```
extensions/
├── manifest.json           # Manifest V3 declaration
├── background.js           # Service worker — download, capture, antrean, badge
├── README.md               # File ini
├── src/
│   ├── config.js           # Konstanta: URL, MIME whitelist, storage keys
│   ├── url_capture.js      # Fetch dari URL → Blob (normalisasi + guard)
│   ├── api.js              # fetch wrapper untuk backend
│   ├── storage.js          # chrome.storage helpers + stats + hash duplikat
│   ├── queue.js            # Antrean offline (IndexedDB) + SHA-256
│   ├── rules.js            # Aturan domain (daftar putih / blokir)
│   ├── scanner.js          # Content script pemindai halaman + tombol hover
│   ├── content_script.js   # Overlay toast di halaman
│   ├── blob_hook.js        # Hook blob: URL di world MAIN
│   └── blob_bridge.js      # Jembatan blob ↔ service worker
├── popup/
│   ├── popup.html          # Status, kuota, batch upload, antrean, riwayat
│   ├── popup.css
│   └── popup.js
├── options/
│   ├── options.html        # API key, backend URL, aturan domain, fitur
│   ├── options.css
│   └── options.js
└── icons/
    ├── icon-16.png
    ├── icon-48.png
    └── icon-128.png
```

## Cara Install (Development)

1. **Build/Siapkan API Key**:
   - Login ke web Arsip Pintar (https://arsippintar.sinflab.my.id).
   - Buka menu **API Key** → klik **Generate Key**.
   - **Copy** key yang muncul (prefix `apk_`). Key ini hanya ditampilkan
     sekali.

2. **Load extension ke Chrome**:
   - Buka `chrome://extensions/`.
   - Aktifkan **Developer mode** (toggle kanan atas).
   - Klik **Load unpacked** → arahkan ke folder `extensions/` ini.

3. **Konfigurasi**:
   - Klik ikon Arsip Pintar di toolbar → klik **Settings** di footer.
   - Tempel API Key.
   - (Opsional) Ganti Backend URL jika Anda menjalankan server lokal
     (mis. `http://localhost:7000`).
   - Klik **Tes Koneksi** untuk verifikasi.

4. **Selesai**. Download PDF/gambar dari mana saja — extension otomatis
   memproses di background.

## Arsipkan dari URL

Lima cara untuk mengarsipkan dokumen **tanpa mengunduhnya ke komputer
lebih dulu**:

| Cara                                | Langkah                                                             |
| ---------------------------------- | ------------------------------------------------------------------- |
| **Klik-kanan**                     | Klik-kanan link/gambar di halaman → **Simpan ke Arsip Pintar**         |
| **Hover (ala Google Drive)**       | Arahkan kursor ke link/gambar kandidat → muncul tombol **“⤓ Simpan ke Arsip Pintar”** di sampingnya |
| **Panel halaman**                  | Panel di pojok kanan bawah berisi daftar kandidat → **Arsipkan** / **Arsipkan semua** |
| **Address bar**                    | Ketik `arsip https://.../krs.pdf` di address bar, lalu Enter           |
| **Popup extension**                | Klik ikon extension → tempel URL di kolom "Arsipkan dari URL" → **Arsipkan** |

Alurnya sama dengan auto-download: URL → fetch → validasi tipe →
upload → OCR + klasifikasi IndoBERT → disimpan (atau diabaikan diam-diam
jika bukan dokumen akademik).

Tidak ada endpoint baru di backend — file diambil di sisi extension lalu
dikirim ke `POST /api/dokumen/extension-upload` seperti biasa.

### Pemindai halaman (scanner)

Portal akademik sering menampilkan dokumen sebagai **halaman cetak**
atau **iframe**, bukan sebagai file yang diunduh. Event
`chrome.downloads` tidak menangkap kasus itu, jadi `src/scanner.js`
(content script) memindai DOM dan mengenali:

- link ke file `.pdf`
- link ke gambar dokumen (`.png`, `.jpg`, `.webp`, `.bmp`, `.tiff`) —
  sertifikat dan KRS sering berupa gambar, bukan PDF
- elemen `<img>` berukuran dokumen (icon/avatar kecil diabaikan)
- `<iframe>`/`<embed>` yang memuat PDF
- link dengan atribut `download`, atau URL berkeyword cetak/print/unduh

Scanner **tidak mengirim isi halaman** ke server. Yang dikirim hanya URL
file yang Anda pilih, lalu file itu diunduh dan dikirim ke endpoint upload
seperti biasa — dengan klasifikasi OCR + IndoBERT seperti file lain.

### Antrean offline & duplikat

- Upload yang gagal karena jaringan mati tidak hilang: file disimpan di
  IndexedDB (`src/queue.js`) dan dikirim ulang tiap menit
  (alarm `ap-queue-retry`), atau manual lewat tombol **Kirim ulang**.
- Setiap file di-hash SHA-256. Hash yang sama pernah diarsipkan →
  file **tidak** dikirim ulang. Hash yang sama masih di antrean →
  tidak digandakan.
- Badge pada ikon extension menampilkan jumlah file yang tertahan.

### Normalisasi URL

- Link tanpa scheme otomatis diberi `https://`.
- Link Google Drive `/file/d/<id>/view` dikonversi ke
  `https://drive.google.com/uc?export=download&id=<id>`.

### Keterbatasan

Portal yang mewajibkan login bisa gagal dimuat: cookie `SameSite=Lax`
tidak dikirim lintas situs dari extension. Extension mencoba fetch dari
service worker, lalu jatuh ke fetch di konteks halaman (tab yang sama
origin) sebagai cadangan — jalur kedua inilah yang dipakai scanner,
karena ia tahu tab mana yang sedang membuka portal tersebut. Kalau
keduanya gagal, extension menampilkan pesan "Gagal mengambil file dari URL".

## File yang Ditolak Diam-diam

Installer, executable, dan arsip **tidak pernah dibaca** — request
ditolak sebelum unduhan berjalan, di dua sisi:

- **Extension**: `src/config.js` → `BLOCKED_EXTENSIONS` (cek URL/nama file
  sebelum fetch) dan `BLOCKED_MIMES` (cek header `Content-Type`).
- **Server**: `backend/app/core/archive_engine.py` →
  `BLOCKED_UPLOAD_EXTENSIONS`, dicek **sebelum** `file.read()`, jadi file
  tidak pernah masuk RAM server.

Ditambah deteksi *magic byte* (`src/url_capture.js` →
`detectMimeFromBytes`): file yang menyamar sebagai PDF tapi sebenarnya
`.exe`/`.zip` dipotong setelah 16 byte pertama dan dibatalkan.

## Konfigurasi Default

| Item             | Nilai                                            |
| ---------------- | ------------------------------------------------ |
| Backend URL      | `https://arsippintar.sinflab.my.id`                |
| API endpoint     | `POST /api/dokumen/extension-upload`             |
| Max file size    | 10 MB (sesuai PRD NFR-01)                        |
| MIME diterima    | `application/pdf`, `image/png`, `image/jpeg`, `image/webp`, `image/bmp`, `image/tiff` |
| Ekstensi diterima| `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tiff` |
| File ditolak diam-diam | `.exe`, `.msi`, `.apk`, `.dll`, `.sh`, `.zip`, `.iso`, dll. |
| Permission baru  | `contextMenus`, `omnibox` (v1.1) — **v1.2 tidak menambah permission** |
| Omni-box keyword | `arsip`                                        |
| Shortcut         | `Ctrl+Shift+A` arsip tab · `Ctrl+Shift+S` pindai · `Ctrl+Shift+U` retry antrean |
| Aturan domain    | Semua domain (default). Bisa diubah di Settings → Aturan Domain |

> **Catatan**: `.gif` sengaja tidak termasuk daftar diterima karena backend
> (`archive_engine.py::ALLOWED_UPLOAD_MIMES`) belum mendukung format itu —
> file GIF ditolak lebih awal di extension supaya tidak buang bandwidth.

## Aturan Domain

Pengaturan → **Aturan Domain** menyimpan dua daftar:

- **Daftar putih** — dalam mode "Hanya daftar putih", hanya domain ini
  yang diawasi.
- **Daftar blokir** — selalu menang atas daftar putih; file dari domain
  ini **tidak pernah dibaca**.

Pola yang didukung: `portal.sinf-uinsa.ac.id` (host persis),
`*.sinflab.my.id` (host persis + subdomain), `*` (semua).

Domain dari aplikasi Arsip Pintar sendiri otomatis dilewati.

## Perilaku Privasi

- **API key disimpan lokal** di `chrome.storage.local` (tidak sync ke
  Google account).
- **File tidak pernah ditulis ke disk** oleh extension — di-fetch via
  HTTP, di-bungkus sebagai `Blob`, langsung di-upload, lalu di-GC.
  (Pengecualian: file yang gagal upload disimpan sementara di IndexedDB
  sebagai antrean offline, lalu dihapus setelah berhasil terkirim.)
- Extension **membaca struktur DOM** halaman yang terbuka untuk mencari
  kandidat dokumen (tautan, gambar, iframe). Yang dibaca hanya atribut
  `href`/`src` — **isi teks halaman tidak pernah dikirim ke server**.
  Yang terkirim ke server hanyalah file yang Anda pilih untuk diarsipkan.
- Tidak ada fetch yang terjadi tanpa perintah user: auto-download
  (event browser), klik-kanan, hover + tombol, panel, omni-box, atau
  popup.
- **Request header**: hanya `Authorization: Bearer <API_KEY>`. Tidak ada
  tracking/telemetry.

## Pengembangan Lanjutan

### File-file yang perlu diedit saat fitur berubah

| Ingin mengubah…              | Edit file                                 |
| ---------------------------- | ----------------------------------------- |
| Tambah tipe file diterima    | `src/config.js` → `ALLOWED_MIME_PREFIXES` |
| Tambah file yang diblokir    | `src/config.js` → `BLOCKED_EXTENSIONS`, `BLOCKED_MIMES` |
| Ubah aturan capture URL      | `src/url_capture.js`                       |
| Ubah judul context menu      | `background.js` → `createContextMenu()`    |
| Ubah keyword omni-box        | `manifest.json` → `omnibox.keyword`        |
| Ubah shortcut keyboard       | `manifest.json` → `commands`               |
| Ganti backend default        | `src/config.js` → `DEFAULT_BACKEND_BASE_URL` |
| Ubah notifikasi              | `background.js` → `notify()`             |
| Ubah aturan domain           | `src/rules.js` + `options/options.html`    |
| Ubah apa yang dikenali scanner | `src/scanner.js` → `collectCandidates()`  |
| Ubah batas/jadwal antrean    | `src/queue.js` + `background.js` → `processQueue()` |
| Ubah layout popup            | `popup/popup.html` + `popup.css`          |
| Tambah kolom di statistik    | `src/storage.js` + `background.js`        |

### Testing manual

```bash
# 1. Build backend lokal (lihat backend/README.md).
# 2. Set Backend URL di extension ke http://localhost:7000.
# 3. Download file PDF dari halaman mana saja → cek:
#    - chrome://extensions → Service Worker console (untuk log upload)
#    - chrome://extensions → klik "service worker" link → console
#    - Backend log FastAPI
#    - MinIO bucket untuk file tersimpan
#
# 4. Uji capture dari URL:
#    - Klik-kanan link PDF → "Simpan ke Arsip Pintar"
#    - Ketik "arsip https://host/file.pdf" di address bar
#    - Tempel URL di popup → "Arsipkan"
#
# 5. Uji penolakan file installer:
#    - Klik-kanan link .exe/.msi/.apk → tidak ada unduhan, tidak ada upload
#    - URL .pdf yang isinya .exe (disamarkan) → ditolak, file tidak dibaca penuh
#
# 6. Uji scanner (v1.2):
#    - Buka halaman portal yang memuat link PDF / gambar sertifikat
#    - Hover ke link → muncul tombol "⤓ Simpan ke Arsip Pintar"
#    - Klik → file masuk ke Arsip Pintar & diklasifikasi
#    - Panel pojok kanan bawah menampilkan daftar kandidat
#    - Ctrl+Shift+S → buka/tutup panel dari keyboard
#
# 7. Uji antrean offline (v1.2):
#    - Matikan Wi-Fi → download PDF → upload gagal → badge ikon muncul
#    - Popup → Antrean Offline berisi 1 file
#    - Nyalakan Wi-Fi → tunggu ≤ 1 menit → file terkirim otomatis
#
# 8. Uji aturan domain (v1.2):
#    - Settings → Aturan Domain → mode "Hanya daftar putih"
#    - Tambahkan domain portal → PDF dari luar domain tidak terarsip
#
# 9. Uji upload massal (v1.2):
#    - Popup → Upload Massal → pilih 5 PDF → progres per file
```

### Catatan Manifest V3

- Service worker **tidak persisten** — bisa di-kill Chrome saat idle.
  State yang perlu persisten harus di `chrome.storage` (sudah kami
  lakukan).
- `host_permissions` menggunakan `<all_urls>` karena extension harus
  bisa fetch file dari domain mana saja (siakad, student portal, dll).
  Audit security implications sebelum produksi.
- `omnibox` keyword `arsip` menambah satu entry point baru; teks yang
  diketik setelah keyword diperlakukan sebagai URL.

## Lisensi

Internal — IS Capstone 2026.
