/**
 * Capture dokumen dari URL — dipakai oleh context menu dan omni-box.
 *
 * Alur:
 *   URL → normalisasi → cek blokir → fetch → Blob → upload → klasifikasi
 *
 * Dua jalur fetch, dipilih berurutan:
 *
 *   1. Service worker (fetch + credentials:"include")
 *      Berhasil untuk URL publik / direct-download. Cookie sesi portal
 *      academic TIDAK ikut terkirim karena SameSite=Lax menolak
 *      cross-site request dari extension ke origin lain.
 *
 *   2. Page context (executeScript di world MAIN)
 *      Fallback saat jalur 1 kena 401/403. Dijalankan di dalam tab yang
 *      punya origin sama dengan target → cookie sesi ikut, dan CORS
 *      tidak jadi masalah karena request-nya same-origin.
 *
 * Keduanya hanya membaca PDF/gambar. Installer/executable sudah disaring
 * oleh `isBlockedExtension`/`isAllowedFile` sebelum fetch.
 */

import {
  MAX_FILE_SIZE_BYTES,
  isAllowedFile,
  isBlockedExtension,
  filenameFromUrl,
  fallbackFilename,
  parseFilenameFromContentDisposition,
  needsBetterFilename,
} from "./config.js"

/**
 * Deteksi tipe file dari magic bytes (header file).
 *
 * Dipakai sebagai penjaga kedua. Content-Type dari server bisa dipalsukan:
 *   - "application/pdf" padahal isinya executable
 *   - "application/octet-stream" tanpa nama file yang berguna
 *
 * Kalau magic bytes menunjukkan executable/arsip, file ditolak tanpa
 * sempat dibaca seluruhnya.
 */
export function detectMimeFromBytes(bytes) {
  if (!bytes || bytes.length < 4) return null

  const startsWith = (arr) => arr.every((b, i) => bytes[i] === b)

  // ── Dokumen ──────────────────────────────────────────────────────────
  if (startsWith([0x25, 0x50, 0x44, 0x46])) return "application/pdf" // %PDF
  if (startsWith([0x89, 0x50, 0x4e, 0x47])) return "image/png"
  if (startsWith([0xff, 0xd8, 0xff])) return "image/jpeg"
  if (startsWith([0x47, 0x49, 0x46, 0x38])) return "image/gif"
  if (startsWith([0x42, 0x4d])) return "image/bmp" // BM
  if (startsWith([0x49, 0x49, 0x2a, 0x00])) return "image/tiff" // II*
  if (startsWith([0x4d, 0x4d, 0x00, 0x2a])) return "image/tiff" // MM*

  // RIFF....WEBP — byte 0-3 "RIFF", byte 8-11 "WEBP"
  if (
    startsWith([0x52, 0x49, 0x46, 0x46]) &&
    bytes.length >= 12 &&
    bytes[8] === 0x57 && bytes[9] === 0x45 && bytes[10] === 0x42 && bytes[11] === 0x50
  ) {
    return "image/webp"
  }

  // ── Bukan dokumen (signature executable / arsip) ────────────────────
  if (startsWith([0x4d, 0x5a])) return "application/x-msdownload" // MZ (exe/dll)
  if (startsWith([0x50, 0x4b])) return "application/zip" // PK (zip/apk/docx)
  if (startsWith([0x7f, 0x45, 0x4c, 0x46])) return "application/x-elf" // ELF
  if (startsWith([0x64, 0x65, 0x78, 0x0a])) return "application/x-dex" // dex (APK)
  if (startsWith([0x1f, 0x8b])) return "application/gzip"
  if (startsWith([0x37, 0x7a, 0xbc, 0xaf])) return "application/x-7z-compressed"
  if (startsWith([0x52, 0x61, 0x72, 0x21])) return "application/x-rar-compressed"
  if (startsWith([0x21, 0x3c, 0x61, 0x72, 0x63, 0x68, 0x3e])) return "application/x-tar"

  return null
}

/**
 * Normalisasi URL sebelum dipakai.
 *
 * Dua kasus yang sering muncul:
 *   - Google Drive share link → harus diubah ke endpoint export download,
 *     kalau tidak isinya halaman HTML viewer, bukan PDF.
 *   - URL tanpa skema ("arsippintar.sinflab.my.id/x.pdf") → tambahkan https.
 *
 * Return { url, note } — note = pesan informatif untuk log.
 */
export function normalizeUrl(rawUrl) {
  let url = String(rawUrl || "").trim()
  if (!url) return { url: "", note: null }

  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(url)) {
    url = `https://${url}`
  }

  let note = null

  try {
    const parsed = new URL(url)
    const host = parsed.hostname.toLowerCase()

    // Google Drive: /file/d/<id>/view → /uc?export=download&id=<id>
    const driveMatch = parsed.pathname.match(/^\/file\/d\/([a-zA-Z0-9_-]+)/)
    if (host.endsWith("drive.google.com") && driveMatch) {
      parsed.hostname = "drive.google.com"
      parsed.pathname = "/uc"
      parsed.search = `?export=download&id=${driveMatch[1]}`
      note = "Google Drive link dikonversi ke mode unduh langsung"
    }

    url = parsed.toString()
  } catch {
    /* URL tidak valid — biarkan apa adanya, caller akan menolak */
  }

  return { url, note }
}

/**
 * Ambil Blob dari URL. Return { blob, filename, mimeType } atau
 * { error } kalau gagal.
 *
 * `tabId` opsional — dipakai untuk fallback page-context. Kalau tidak
 * ada tab yang cocok, jalur 1 aja yang dicoba.
 */
export async function captureUrlToBlob({ url, tabId = null, maxBytes = MAX_FILE_SIZE_BYTES }) {
  // ── Guard: jangan pernah baca file terblokir ────────────────────────────
  // Dicek dari URL DAN dari nama file yang akan turun dari Content-Disposition.
  // Penting: cek ini terjadi SEBELUM fetch, jadi .exe/.msi/.apk tidak pernah
  // masuk ke memori.
  if (isBlockedExtension(url)) {
    return { error: "blocked_type", silent: true }
  }

  let res = null
  let usedPageContext = false

  try {
    res = await fetch(url, { credentials: "include", redirect: "follow" })
  } catch (err) {
    // Network error / CORS — coba jalur page-context.
    const fallback = await tryPageContext({ url, tabId, maxBytes })
    if (fallback) return fallback
    return { error: "fetch_failed", message: err.message }
  }

  if (res.status === 401 || res.status === 403) {
    // Auth gagal → cookie sesi tidak ikut. Coba page-context.
    try { res.body?.cancel() } catch { /* best effort */ }
    const fallback = await tryPageContext({ url, tabId, maxBytes })
    if (fallback) return fallback
    return { error: "forbidden", message: `HTTP ${res.status}` }
  }

  if (!res.ok) {
    return { error: "http_error", message: `HTTP ${res.status}` }
  }

  const contentType = (res.headers.get("content-type") || "").split(";")[0].trim().toLowerCase()
  const contentDisposition = res.headers.get("content-disposition")

  // Nama dari Content-Disposition dicek TERLEBIH DAHULU. Kalau nama ini
  // terblokir, jangan sampai ketimpa nama turunan dari URL — kalau tidak
  // "setup.exe" di header bisa lolos lewat nama ".pdf" di path.
  const cdFilename = parseFilenameFromContentDisposition(contentDisposition) || ""
  if (isBlockedExtension(cdFilename)) {
    try { res.body?.cancel() } catch { /* best effort */ }
    return { error: "blocked_type", silent: true }
  }

  let filename = cdFilename
  if (!filename || needsBetterFilename(filename, contentType)) {
    filename = filenameFromUrl(url) || filename
  }
  if (!filename) {
    filename = fallbackFilename(contentType)
  }
  if (!filename) {
    try { res.body?.cancel() } catch { /* best effort */ }
    return { error: "unsupported_type", silent: true }
  }

  // ── Guard kedua: nama file dari server bisa jadi .exe ──────────────────
  if (isBlockedExtension(filename)) {
    try { res.body?.cancel() } catch { /* best effort */ }
    return { error: "blocked_type", silent: true }
  }
  if (!isAllowedFile({ mimeType: contentType, filename, url })) {
    try { res.body?.cancel() } catch { /* best effort */ }
    return { error: "unsupported_type", silent: true }
  }

  // ── Guard ketiga: signature file ──────────────────────────────────────
  // Content-Type bisa dipalsukan, jadi file dibuka secara streaming:
  // hanya header (16 byte pertama) dibaca untuk dicek. Kalau ternyata
  // executable/arsip, stream dibatalkan — sisa file tidak pernah dibaca.
  const sniffed = await sniffStream(res.body)
  if (sniffed.error) {
    return { error: sniffed.error, silent: sniffed.silent !== false }
  }

  const mimeType = sniffed.mimeType || contentType
  // Signature dan Content-Type harus konsisten — kalau server bilang PDF
  // tapi isinya PNG, pakai hasil signature (lebih tepercaya).
  if (sniffed.mimeType && !isAllowedFile({ mimeType: sniffed.mimeType, filename, url })) {
    return { error: "blocked_type", silent: true }
  }

  const blob = sniffed.blob
  if (blob.size > maxBytes) {
    return { error: "oversize", silent: true }
  }

  return { blob, filename, mimeType: mimeType || blob.type }
}

/**
 * Baca response body secara streaming: peek header dulu, cek signature,
 * baru lanjut baca sisanya.
 *
 * Return:
 *   { blob, mimeType }  — file valid, sudah di-buffer penuh
 *   { error, silent }   — file ditolak (stream dibatalkan)
 */
async function sniffStream(body) {
  if (!body) {
    return { error: "fetch_failed", silent: false }
  }

  const reader = body.getReader()
  const chunks = []
  let total = 0
  let head = null

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      if (head === null) {
        head = new Uint8Array(value.slice(0, 16))
        const detected = detectMimeFromBytes(head)
        // Signature menunjukkan file non-dokumen → batalkan stream.
        if (detected && !DOCUMENT_MIMES.has(detected)) {
          await reader.cancel()
          return { error: "blocked_type", silent: true }
        }
      }

      chunks.push(value)
      total += value.byteLength
    }
  } catch (err) {
    return { error: "fetch_failed", message: err.message, silent: false }
  }

  const blob = new Blob(chunks)
  return { blob, mimeType: detectMimeFromBytes(head) }
}

// MIME yang sah untuk dokumen akademik — dipakai sebagai acuan saat
// mengecek signature file.
export const DOCUMENT_MIMES = new Set([
  "application/pdf",
  "image/png",
  "image/jpeg",
  "image/gif",
  "image/webp",
  "image/bmp",
  "image/tiff",
])

/**
 * Jalur kedua: fetch dari dalam halaman web.
 *
 * Hanya berhasil kalau ada tab dengan origin yang sama dengan target
 * URL — request-nya jadi same-origin sehingga cookie sesi ikut dan
 * CORS tidak menghalangi.
 */
async function tryPageContext({ url, tabId, maxBytes }) {
  let targetTabId = tabId

  if (!targetTabId) {
    try {
      const pattern = originPatternFor(url)
      if (!pattern) return null
      const tabs = await chrome.tabs.query({ url: pattern })
      if (!tabs?.length) return null
      targetTabId = tabs[0].id
    } catch {
      return null
    }
  }

  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: targetTabId },
      world: "MAIN",
      func: fetchInPage,
      args: [url, maxBytes],
    })

    const payload = results?.[0]?.result
    if (!payload || !payload.base64) {
      if (payload?.error) return { error: "fetch_failed", message: payload.error }
      return null
    }

    const bin = atob(payload.base64)
    const bytes = new Uint8Array(bin.length)
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)

    // Guard signature — sama seperti jalur service worker. Page-context
    // sudah mengunduh seluruh file ke base64, jadi tidak bisa di-cancel
    // di tengah, tapi tetap kita tolak sebelum masuk ke upload.
    const detected = detectMimeFromBytes(bytes.slice(0, 16))
    if (detected && !DOCUMENT_MIMES.has(detected)) {
      return { error: "blocked_type", silent: true }
    }

    const mimeType = (payload.type || "").split(";")[0].trim().toLowerCase()
    const cdFilename = payload.filename || ""
    if (isBlockedExtension(cdFilename)) {
      return { error: "blocked_type", silent: true }
    }

    let filename = cdFilename
    if (!filename || needsBetterFilename(filename, mimeType)) {
      filename = filenameFromUrl(url) || filename
    }
    if (!filename) filename = fallbackFilename(mimeType)
    if (!filename) return { error: "unsupported_type", silent: true }
    if (isBlockedExtension(filename)) return { error: "blocked_type", silent: true }
    if (!isAllowedFile({ mimeType, filename, url })) {
      return { error: "unsupported_type", silent: true }
    }

    const blob = new Blob([bytes], { type: mimeType })
    if (blob.size > maxBytes) return { error: "oversize", silent: true }

    return { blob, filename, mimeType: mimeType || blob.type }
  } catch (err) {
    return { error: "fetch_failed", message: err.message }
  }
}

/** "https://host/path" → "https://host/*" (pola untuk chrome.tabs.query) */
function originPatternFor(url) {
  try {
    const parsed = new URL(url)
    return `${parsed.origin}/*`
  } catch {
    return null
  }
}

/**
 * Dijalankan DI DALAM halaman web (world MAIN).
 * Tidak boleh memakai variabel atau import dari modul ini.
 */
function fetchInPage(url, maxBytes) {
  return (async () => {
    try {
      const res = await fetch(url, { credentials: "include", redirect: "follow" })
      if (!res.ok) {
        return { error: `HTTP ${res.status}` }
      }
      const cd = res.headers.get("content-disposition") || ""
      const nameMatch = cd.match(/filename\*?=(?:UTF-8'')?([^;]+)/i)
      const blob = await res.blob()
      if (blob.size > maxBytes) {
        return { error: "too_large" }
      }
      const bytes = new Uint8Array(await blob.arrayBuffer())
      let bin = ""
      const CHUNK = 0x8000
      for (let i = 0; i < bytes.length; i += CHUNK) {
        bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK))
      }
      return {
        base64: btoa(bin),
        type: blob.type,
        filename: nameMatch ? nameMatch[1].trim().replace(/^["']|["']$/g, "") : "",
      }
    } catch (e) {
      return { error: String(e?.message || e) }
    }
  })()
}
