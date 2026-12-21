/**
 * HTTP client untuk komunikasi dengan backend Arsip Pintar.
 *
 * Hanya dua endpoint yang dipakai extension:
 *   1. POST {baseUrl}/api/dokumen/extension-upload  (F-UPL-02, silent)
 *   2. GET  {baseUrl}/api/auth/me                  (sanity-check API key)
 *
 * Selalu pakai API Key Bearer token (PRD F-AUTH-03). Tidak pernah
 * pakai JWT — extension tidak memiliki flow login user.
 */

import { EXTENSION_UPLOAD_PATH, API_PREFIX } from "./config.js"

/**
 * Bangun URL lengkap dari base + path. Normalisasi: hapus trailing slash
 * di base, pastikan single slash di antara.
 */
export function buildUrl(baseUrl, path) {
  const base = (baseUrl || "").replace(/\/+$/, "")
  return `${base}${path}`
}

/**
 * Test koneksi: hit /auth/me dengan API key. Return user info kalau
 * berhasil, atau error message string kalau gagal.
 */
export async function testConnection({ baseUrl, apiKey }) {
  if (!apiKey) throw new Error("API key belum diisi")
  if (!baseUrl) throw new Error("Backend URL belum diisi")

  const url = buildUrl(baseUrl, `${API_PREFIX}/auth/me`)
  const res = await fetch(url, {
    method: "GET",
    headers: { Authorization: `Bearer ${apiKey}` },
  })

  if (res.status === 401) {
    throw new Error("API key tidak valid atau sudah di-revoke")
  }
  if (!res.ok) {
    const body = await safeReadBody(res)
    throw new Error(`HTTP ${res.status}: ${body || res.statusText}`)
  }
  return await res.json()
}

/**
 * Upload satu file ke endpoint extension-upload.
 *
 * Return shape (selalu sukses throw/return — FE tidak raise pada
 * accepted=false, itu bagian dari happy path "silent ignore"):
 *   { accepted: boolean, reason?: string, dokumen?: object }
 *
 * Caller harus bedakan 3 status:
 *   - accepted=true   → disimpan, kasih notifikasi sukses (opsional)
 *   - accepted=false  → silent ignore, JANGAN ganggu user
 *   - throw           → error jaringan / 5xx / payload > limit
 */
// export async function uploadExtensionFile({ baseUrl, apiKey, blob, filename, mimeType }) {
//   if (!apiKey) throw new Error("API key belum diisi")
//   if (!baseUrl) throw new Error("Backend URL belum diisi")
//   if (!blob) throw new Error("Blob kosong")

//   const url = buildUrl(baseUrl, EXTENSION_UPLOAD_PATH)
//   const form = new FormData()
//   // Nama field HARUS "file" (lihat backend router.py /dokumen/extension-upload).
//   form.append("file", blob, filename || "download")

//   const res = await fetch(url, {
//     method: "POST",
//     headers: { Authorization: `Bearer ${apiKey}` },
//     body: form,
//   })

//   // Backend selalu return 200 untuk extension-upload (bahkan saat silent
//   // ignore). Jadi status code bukan indikator sukses/gagal arsip —
//   // hanya indikator error jaringan / server crash.
//   if (!res.ok) {
//     const body = await safeReadBody(res)
//     const err = new Error(`HTTP ${res.status}: ${body || res.statusText}`)
//     err.status = res.status
//     throw err
//   }

//   return await res.json() // { accepted, reason?, dokumen? }
// }
export async function uploadExtensionFile({ baseUrl, apiKey, blob, filename, mimeType }) {
  if (!apiKey) throw new Error("API key belum diisi")
  if (!baseUrl) throw new Error("Backend URL belum diisi")
  if (!blob) throw new Error("Blob kosong")

  const url = buildUrl(baseUrl, EXTENSION_UPLOAD_PATH)
  const form = new FormData()

  // 1. Tentukan MIME Type yang valid (Fallback dari nama file jika octet-stream)
  let finalMime = mimeType || blob.type || "application/pdf"
  const cleanFilename = filename || "download.pdf"

  if ((finalMime === "application/octet-stream" || !finalMime) && cleanFilename.endsWith(".pdf")) {
    finalMime = "application/pdf"
  }

  // 2. Bungkus ulang Blob dengan MIME type yang valid
  const cleanBlob = blob.type === finalMime ? blob : new Blob([blob], { type: finalMime })

  // 3. Masukkan ke FormData
  form.append("file", cleanBlob, cleanFilename)

  const res = await fetch(url, {
    method: "POST",
    headers: { 
      Authorization: `Bearer ${apiKey}`,
      // Catatan: JANGAN tambahkan "Content-Type" header secara manual di sini!
      // Browser akan otomatis menyusun Content-Type: multipart/form-data beserta boundary-nya.
    },
    body: form,
  })

  if (!res.ok) {
    const body = await safeReadBody(res)
    const err = new Error(`HTTP ${res.status}: ${body || res.statusText}`)
    err.status = res.status
    throw err
  }

  return await res.json()
}

/**
 * Baca body response sebagai text dengan batas ukuran, supaya pesan
 * error dari backend yang HTML panjang tidak bikin popup meledak.
 */
async function safeReadBody(res) {
  try {
    const text = await res.text()
    return text.length > 500 ? text.slice(0, 500) + "…" : text
  } catch {
    return ""
  }
}

/**
 * Ambil statistik penyimpanan (kuota terpakai) user.
 * Dipakai popup untuk menampilkan barra kuota.
 */
export async function fetchStorageStat({ baseUrl, apiKey }) {
  if (!apiKey) throw new Error("API key belum diisi")
  const url = buildUrl(baseUrl, `${API_PREFIX}/dashboard/storage`)
  const res = await fetch(url, {
    method: "GET",
    headers: { Authorization: `Bearer ${apiKey}` },
  })
  if (!res.ok) {
    const body = await safeReadBody(res)
    throw new Error(`HTTP ${res.status}: ${body || res.statusText}`)
  }
  return await res.json()
}

/**
 * Ambil antrian dokumen yang perlu ditinjau user.
 *
 * CATATAN: endpoint konfirmasi-label di backend hanya menerima JWT
 * (butuh login web), bukan API key. Jadi extension hanya bisa
 * MENAMPILKAN antrian ini — konfirmasi dilakukan user di web app.
 */
export async function fetchReviewQueue({ baseUrl, apiKey }) {
  if (!apiKey) throw new Error("API key belum diisi")
  const url = buildUrl(baseUrl, `${API_PREFIX}/dokumen/perlu-tinjauan`)
  const res = await fetch(url, {
    method: "GET",
    headers: { Authorization: `Bearer ${apiKey}` },
  })
  if (!res.ok) {
    const body = await safeReadBody(res)
    throw new Error(`HTTP ${res.status}: ${body || res.statusText}`)
  }
  return await res.json()
}

/**
 * Daftar dokumen terbaru milik user (riwayat di sisi server).
 */
export async function fetchRecentDocuments({ baseUrl, apiKey, limit = 10 }) {
  if (!apiKey) throw new Error("API key belum diisi")
  const url = buildUrl(
    baseUrl,
    `${API_PREFIX}/dokumen?limit=${Math.min(limit, 50)}`,
  )
  const res = await fetch(url, {
    method: "GET",
    headers: { Authorization: `Bearer ${apiKey}` },
  })
  if (!res.ok) {
    const body = await safeReadBody(res)
    throw new Error(`HTTP ${res.status}: ${body || res.statusText}`)
  }
  return await res.json()
}
