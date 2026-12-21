/**
 * Konstanta & default configuration untuk extension.
 *
 * Dipakai bersama oleh background, popup, dan options. Tidak boleh berisi
 * state runtime — semuanya harus bisa di-import ulang tanpa efek samping.
 */

// Domain backend sesuai PRD/PRD Modul 1: arsippintar.sinflab.my.id.
// Dev override ada di options page (user bisa ganti ke localhost).
export const DEFAULT_BACKEND_BASE_URL = "https://arsippintar.sinflab.my.id"

// Path prefix BE (lihat frontend/.env.production).
export const API_PREFIX = "/api"

// Endpoint khusus ekstensi (F-UPL-02). Backend return 200 + accepted=true
// saat file disimpan, atau accepted=false saat silent ignore.
export const EXTENSION_UPLOAD_PATH = `${API_PREFIX}/dokumen/extension-upload`

// Batas ukuran file. PRD NFR-01: file > 10 MB ditolak Nginx sebelum masuk
// ke RAM FastAPI untuk mencegah OOM. Extension skip lebih awal supaya
// tidak buang bandwidth untuk file yang pasti ditolak.
export const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024

// MIME yang boleh di-archive otomatis. Di luar ini = file random (zip,
// installer, gambar profil, dll) yang hampir pasti bukan dokumen akademik.
//
// Backend tetap jadi hakim terakhir (IndoBERT akan reject yang non-akademik),
// tapi whitelist di sisi extension menghindari upload sia-sia.
//
// MIME eksplisit non-whitelist SELALU ditolak (lihat isAllowedFile).
// octet-stream/binary-octet-stream adalah kasus khusus: server sering
// kirim ini untuk PDF/gambar yang tidak punya Content-Type akurat, jadi
// kita biarkan ekstensi filename yang memutuskan.
export const ALLOWED_MIME_PREFIXES = [
  "application/pdf",
  "image/",
]

// MIME yang diperlakukan sebagai "tidak ada info" — biarkan ekstensi
// yang menentukan, jangan auto-reject.
export const MIME_FALLBACK_TO_EXTENSION = [
  "application/octet-stream",
  "binary/octet-stream",
  "",
  undefined,
  null,
]

// MIME eksplisit untuk installer/executable/arsip. Ini dikunci (bukan
// "fallback ke ekstensi") karena jelas-jelas bukan dokumen —
// extension .exe pun akan ditolak, dan file-nya tidak pernah dibaca.
export const BLOCKED_MIMES = [
  "application/x-msdownload",
  "application/x-msdos-program",
  "application/x-msi",
  "application/x-ms-installer",
  "application/vnd.microsoft.portable-executable",
  "application/vnd.android.package-archive",
  "application/x-apple-diskimage",
  "application/vnd.debian.binary-package",
  "application/x-rpm",
  "application/java-archive",
  "application/x-sh",
  "application/x-shellscript",
  "application/zip",
  "application/x-zip-compressed",
  "application/x-rar-compressed",
  "application/vnd.rar",
  "application/x-7z-compressed",
  "application/x-tar",
  "application/gzip",
  "application/x-bzip2",
  "application/x-xz",
  "application/x-cab",
  "application/x-iso9660-image",
]

// MIME yang SEBENARNYA didukung server tapi belum termasuk daftar di
// atas. Backend (app/core/archive_engine.py) hanya menerima PDF, PNG,
// JPEG, WEBP, BMP, dan TIFF — jadi GIF tidak bisa diklasifikasi dan
// akan ditolak diam-diam. Kita tolak lebih awal di sisi extension
// supaya tidak buang bandwidth.
//
// Lihat: backend/app/core/archive_engine.py::ALLOWED_UPLOAD_MIMES
export const UNSUPPORTED_MIMES = [
  "image/gif",
]

// Ekstensi file yang boleh di-archive ketika Content-Type dari server
// tidak akurat (mis. server kirim application/octet-stream untuk PDF).
export const ALLOWED_EXTENSIONS = [
  ".pdf",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".bmp",
  ".tiff",
]

// Ekstensi file yang TIDAK boleh di-archive. Repo ini hanya menangani
// dokumen akademik (PDF/gambar) — installer, executable, dan arsip bukan
// target.
//
// PENTING: file dengan ekstensi ini di-skip SEBELUM fetch, jadi isinya
// tidak pernah dibaca ke memori extension maupun dikirim ke server.
// Ini lebih ketat daripada `isAllowedFile` (yang baru menolak setelah
// file terunduh).
export const BLOCKED_EXTENSIONS = [
  // Windows
  ".exe", ".msi", ".msix", ".msu", ".msp", ".mst",
  ".bat", ".cmd", ".scr", ".com", ".cpl", ".dll", ".sys",
  // Android / mobile
  ".apk", ".aab", ".ipa",
  // macOS / Linux
  ".dmg", ".pkg", ".deb", ".rpm", ".appimage", ".snap", ".flatpak",
  ".app", ".run", ".sh", ".bash", ".zsh", ".ps1", ".vbs", ".jar", ".war",
  // Arsip / image disk
  ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".cab",
  ".iso", ".img",
]

/**
 * Cek apakah nama file / URL menunjuk ke tipe yang diblokir.
 *
 * Parameter boleh berupa filename ("setup.exe") atau URL penuh
 * ("https://host/path/setup.exe?token=abc") — query string dan
 * fragment diabaikan supaya tidak salah tebak.
 */
export function isBlockedExtension(nameOrUrl) {
  if (!nameOrUrl) return false
  const source = String(nameOrUrl).toLowerCase().split("?")[0].split("#")[0]
  const base = source.split(/[\\/]/).pop() || ""
  for (const ext of BLOCKED_EXTENSIONS) {
    if (base.endsWith(ext)) return true
  }
  return false
}

// Pola URL yang selalu di-skip, walaupun MIME/ekstensi lolos:
// - chrome:// / about: / extension internal
// (blob: TIDAK di-skip: dipakai WhatsApp/Telegram Web, diambil via blob_bridge.js)
// - halaman login / tracker
// - asset statis (css/js/gambar icon kecil)
const SKIP_URL_PATTERNS = [
  /^chrome:/i,
  /^about:/i,
  /^moz-extension:/i,
  /^safari-extension:/i,
  /^javascript:/i,
  /^data:/i,
]

// Storage keys (chrome.storage.local). Selalu pakai prefix biar tidak
// tabrakan dengan data lain kalau extension di-load bareng extension lain.
export const STORAGE_KEYS = {
  apiKey: "ap.apiKey",
  backendBaseUrl: "ap.backendBaseUrl",
  autoArchive: "ap.autoArchive",
  showNotifications: "ap.showNotifications",
  recentUploads: "ap.recentUploads", // array {filename, status, ts, reason?}
  stats: "ap.stats", // { archivedCount, ignoredCount, failedCount, lastReset }
  // ── Upgrade v1.2 ──────────────────────────────────────────────
  domainRules: "ap.domainRules", // { mode: "all"|"allowlist", allow: [], deny: [] }
  minConfidence: "ap.minConfidence", // number 0..1 — ambang keyakinan label
  scannerEnabled: "ap.scannerEnabled", // nyalakan pemindai halaman portal
  scannerAutoOpen: "ap.scannerAutoOpen", // panel langsung terbuka saat ada kandidat
  queueAutoRetry: "ap.queueAutoRetry", // retry otomatis antrean offline
  queueMaxItems: "ap.queueMaxItems", // batas jumlah file di antrean
  recentHashes: "ap.recentHashes", // [{hash, ts}] — deteksi duplikat
}

// Default aturan domain: semua domain boleh, tidak ada yang diblokir.
export const DEFAULT_DOMAIN_RULES = {
  mode: "all",
  allow: [],
  deny: [],
}

// Default ambang keyakinan. Di bawah nilai ini dokumen dianggap
// "perlu perhatian" even Though server tetap classifying sendiri.
export const DEFAULT_MIN_CONFIDENCE = 0.5

// Default jumlah maksimum file yang ditahan di antrean offline.
export const DEFAULT_QUEUE_MAX_ITEMS = 50

// Jumlah hash (fingerprint file) yang disimpan untuk deteksi duplikat.
export const MAX_RECENT_HASHES = 500

// Maksimum entri recent uploads yang disimpan lokal (untuk UI popup).
export const MAX_RECENT_UPLOADS = 30

/**
 * Tentukan apakah URL download harus di-skip tanpa dilihat isinya.
 * Dipakai sebelum fetch supaya tidak buang request.
 */
export function shouldSkipUrl(rawUrl, backendBaseUrl = DEFAULT_BACKEND_BASE_URL, referrer = "") {
  if (!rawUrl) return true
  for (const re of SKIP_URL_PATTERNS) {
    if (re.test(rawUrl)) return true
  }

  let appOrigin = ""
  try {
    appOrigin = new URL(backendBaseUrl).origin
  } catch (_) {}

  // 1. Cek apakah referrer (halaman asal klik download, misal web Arsip Pintar atau MinIO)
  // berasal dari aplikasi kita sendiri.
  if (referrer && appOrigin) {
    try {
      if (new URL(referrer).origin === appOrigin) return true
    } catch (_) {}
  }

  // 2. Cek URL download langsung maupun blob:<origin>/...
  try {
    const cleanUrl = rawUrl.startsWith("blob:") ? rawUrl.slice("blob:".length) : rawUrl
    // Jika blob:null/... dan berasal dari tab aplikasi kita (atau tanpa origin jelas dari internal)
    if (rawUrl.startsWith("blob:null/")) {
      // Jika tidak ada referrer eksternal, atau referrer adalah appOrigin, skip
      if (!referrer || (appOrigin && referrer.startsWith(appOrigin))) return true
    }
    const downloadOrigin = new URL(cleanUrl).origin
    if (appOrigin && downloadOrigin === appOrigin) return true
  } catch (_) {}

  return false
}

/**
 * Tentukan apakah MIME type / ekstensi file termasuk whitelist.
 *
 * Aturan:
 *   - MIME eksplisit & di whitelist          → accept (return true)
 *   - MIME eksplisit & BUKAN di whitelist    → reject (return false)
 *   - MIME kosong / octet-stream / no-info    → cek ekstensi dari filename/URL
 *
 * Kasus kedua jarang, tapi terjadi: server kirim `application/zip` atau
 * `video/mp4` dengan nama file `krs.pdf` — kita pilih reject karena
 * itu benar-benar bukan dokumen (bukan cuma server yg pelit Content-Type).
 */
export function isAllowedFile({ mimeType, filename, url }) {
  const m = (mimeType || "").toLowerCase().trim()

  // 0. Installer/executable/arsip → tolak. Dicek lebih dulu karena
  //    file semacam ini tidak boleh dibaca sama sekali, bukan sekadar
  //    "tidak termasuk whitelist".
  if (BLOCKED_MIMES.includes(m)) return false
  if (UNSUPPORTED_MIMES.includes(m)) return false
  if (isBlockedExtension(filename) || isBlockedExtension(url)) return false

  // 1. MIME eksplisit di whitelist → langsung accept.
  if (m && !MIME_FALLBACK_TO_EXTENSION.includes(m)) {
    for (const prefix of ALLOWED_MIME_PREFIXES) {
      if (m === prefix || m.startsWith(prefix)) return true
    }
    // MIME eksplisit tapi bukan whitelist (zip, video, audio, dll).
    return false
  }

  // 2. MIME kosong / octet-stream → cek ekstensi dari filename/URL.
  // Hapus query string dan fragment dulu supaya ".pdf?download=1" cocok.
  const source = (filename || url || "").toLowerCase().split("?")[0].split("#")[0]
  for (const ext of ALLOWED_EXTENSIONS) {
    if (source.endsWith(ext)) return true
  }

  return false
}

// ── Helpers parsing nama file & URL ───────────────────────────────────────

/**
 * Parse filename dari Content-Disposition header.
 * Support format RFC 6266:
 *   attachment; filename="KRS Genap 2024.pdf"
 *   attachment; filename=KRS.pdf
 *   attachment; filename*=UTF-8''KRS%20Genap%202024.pdf
 * Return string nama file, atau null kalau tidak ada.
 */
export function parseFilenameFromContentDisposition(header) {
  if (!header) return null

  // filename*= (RFC 5987 encoded) — prioritas tertinggi.
  const star = header.match(/filename\*\s*=\s*([^;]+)/i)
  if (star) {
    const raw = star[1].trim().replace(/^["']|["']$/g, "")
    // Format: charset'lang'value (mis. UTF-8''KRS%20Genap.pdf)
    const parts = raw.split("'")
    const encoded = parts.length === 3 ? parts[2] : raw
    try {
      return decodeURIComponent(encoded)
    } catch {
      return encoded
    }
  }

  // filename= biasa.
  const plain = header.match(/filename\s*=\s*([^;]+)/i)
  if (plain) {
    return plain[1].trim().replace(/^["']|["']$/g, "")
  }

  return null
}

/**
 * Kembalikan true kalau filename dari Chrome `downloads.onCreated` perlu
 * diganti dari response headers.
 */
export function needsBetterFilename(filename, mimeType) {
  if (!filename) return true
  const base = filename.toLowerCase().split(/[\\/]/).pop() // basename only
  if (!base) return true
  // Nama generic Chrome (download, unnamed, download.pdf asal-asalan).
  if (/^(download|unnamed|file|untitled)(\.[a-z0-9]+)?$/i.test(base)) return true
  // Tidak punya ekstensi file yang umum.
  if (!/\.(pdf|png|jpe?g|gif|webp|bmp|tiff)$/i.test(base)) return true
  return false
}

/**
 * Ambil nama file dari path URL. Aman terhadap query string & fragment.
 * Return "" kalau path-nya tidak punya nama file yang masuk akal.
 */
export function filenameFromUrl(url) {
  try {
    const parsed = new URL(url)
    const base = parsed.pathname.split("/").filter(Boolean).pop() || ""
    let decoded = base
    try {
      decoded = decodeURIComponent(base)
    } catch {
      /* biarkan mentah kalau percent-encoding rusak */
    }
    if (!decoded || decoded.length > 180) return ""
    if (!/\.[a-z0-9]{1,8}$/i.test(decoded)) return ""
    return decoded
  } catch {
    return ""
  }
}

// Ekstensi fallback per Content-Type, dipakai kalau nama file tidak
// bisacki diturunkan dari URL (mis. URL di-/download?id=123).
const EXTENSION_BY_MIME = {
  "application/pdf": ".pdf",
  "image/png": ".png",
  "image/jpeg": ".jpg",
  "image/webp": ".webp",
  "image/bmp": ".bmp",
  "image/tiff": ".tiff",
}

/**
 * Nama file cadangan ketika URL tidak memberi nama yang berguna.
 * Mengembalikan "" kalau MIME-nya di luar daftar dokumen — pemanggil
 * yang memutuskan cara menanganinya.
 */
export function fallbackFilename(mimeType) {
  const ext = EXTENSION_BY_MIME[(mimeType || "").toLowerCase().trim()]
  return ext ? `dokumen${ext}` : ""
}