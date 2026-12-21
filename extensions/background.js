/**
 * Background Service Worker — pusat kendali extension.
 *
 * Sesuai PRD Modul 2 (F-UPL-02): tangkap event download di browser,
 * POST file ke /api/dokumen/extension-upload, jalankan RAM-First engine
 * di server. Kalau AI reject, server return accepted=false dan kita
 * diam (silent ignore — PRD).
 *
 * Strategi event source:
 *   - chrome.downloads.onCreated  → file baru mulai di-download
 *   - chrome.downloads.onChanged  → state.COMPLETE saat file selesai
 *                                  (kita butuh blob final untuk upload)
 *
 * Alasan tidak upload dari onCreated: saat event ini fire, file belum
 * selesai ditulis ke disk. Kita tunggu COMPLETE, baru fetch blob dari
 * fileURL (yang masih valid selama session browser aktif).
 *
 * Import via dynamic import karena service worker Manifest V3 mendukung
 * ES modules lewat "type": "module" di manifest.
 */

import {
  MAX_FILE_SIZE_BYTES,
  shouldSkipUrl,
  isAllowedFile,
  isBlockedExtension,
  parseFilenameFromContentDisposition,
  needsBetterFilename,
} from "./src/config.js"
import {
  loadConfig,
  recordUpload,
  resetStats,
  saveConfig,
  isHashSeen,
  markHashSeen,
} from "./src/storage.js"
import { uploadExtensionFile, testConnection, fetchStorageStat, fetchReviewQueue } from "./src/api.js"
import { isBlobUrl, readBlobFromPage } from "./src/blob_bridge.js"
import { captureUrlToBlob, normalizeUrl, detectMimeFromBytes, DOCUMENT_MIMES } from "./src/url_capture.js"
import {
  enqueue,
  listQueue,
  countQueue,
  getItem,
  deleteItem,
  clearQueue,
  findByHash,
  updateItem,
  pruneQueue,
  sha256Hex,
} from "./src/queue.js"
import { evaluateDomain } from "./src/rules.js"

// ─── Boot ────────────────────────────────────────────────────────────────
chrome.runtime.onInstalled.addListener(() => {
  console.log("[arsip-pintar] installed")
  // Alarm harian untuk housekeeping stats (reset tidak wajib, tapi
  // berguna kalau kita mau kasih ringkasan harian).
  chrome.alarms.create("ap-housekeeping", { periodInMinutes: 60 * 24 })
  // Alarm retry antrean offline (file yang gagal upload karena jaringan).
  // Satu menit adalah nilai minimum Chrome yang masuk akal.
  chrome.alarms.create("ap-queue-retry", { periodInMinutes: 1 })
})

chrome.runtime.onStartup.addListener(() => {
  console.log("[arsip-pintar] started")
  // Coba kirim antrean yang tertinggal dari sesi sebelumnya.
  processQueue().catch((err) =>
    console.warn("[EXT] proses antrean saat startup gagal:", err),
  )
  updateBadge().catch(() => {})
})

// ─── Download interceptor ───────────────────────────────────────────────
// Map downloadId → {url, filename} supaya onChanged tahu file mana
// yang selesai. onChanged tidak bawa URL — cuma id + state.
const pendingDownloads = new Map()

chrome.downloads.onCreated.addListener((item) => {
  // Snapshot saat download baru dimulai.
  // item.filename di onCreated adalah path absolut di disk (mis.
  // "C:\Users\budi\Downloads\KRS.pdf"). Ambil basename-nya saja supaya
  // filter ekstensi di needsBetterFilename & isAllowedFile bekerja benar.
  const rawFilename = item.filename || ""
  const basename = rawFilename.split(/[\\/]/).pop() || rawFilename

  pendingDownloads.set(String(item.id), {
    id: item.id,
    url: item.finalUrl || item.url,
    referrer: item.referrer || "",
    filename: basename,
    mimeType: item.mime,
    bytesTotal: item.fileSize ?? item.totalBytes ?? 0,
    startTs: Date.now(),
  })
})

chrome.downloads.onChanged.addListener(async (delta) => {
  if (!delta.state || delta.state.current !== "complete") return
  const id = String(delta.id)
  let meta = pendingDownloads.get(id)
  pendingDownloads.delete(id)

  // <-- TAMBAHKAN FALLBACK INI (jika Service Worker sempat restart saat download)
  if (!meta) {
    const [item] = await chrome.downloads.search({ id: delta.id })
    if (!item) return
    const rawFilename = item.filename || ""
    meta = {
      id: item.id,
      url: item.finalUrl || item.url,
      referrer: item.referrer || "",
      filename: rawFilename.split(/[\\/]/).pop() || rawFilename,
      mimeType: item.mime,
      bytesTotal: item.fileSize ?? item.totalBytes ?? 0,
      startTs: Date.now(),
    }
  }

  // Off-load ke worker agar listener tidak blocking.
  handleCompletedDownload(meta).catch((err) => {
    console.error("[arsip-pintar] handleCompletedDownload error:", err)
  })
})

// ─── Overlay tab tracker ────────────────────────────────────────────────
// taskId -> Set(tabId): mencatat tab mana yang sudah menampilkan toast
// "processing" untuk satu task, supaya update final (sukses/gagal/ignored)
// tetap sampai ke tab yang sama walaupun user sudah pindah tab saat OCR.
const overlayTabs = new Map()

async function sendOverlay(tabId, payload) {
  const msg = { type: "AP_SHOW_OVERLAY", payload }
  try {
    await chrome.tabs.sendMessage(tabId, msg)
    return true
  } catch (_) {
    // Tab dibuka SEBELUM extension di-load/reload → content script belum ada.
    // Inject manual, lalu kirim ulang.
    try {
      await chrome.scripting.executeScript({
        target: { tabId },
        files: ["src/content_script.js"],
      })
      await chrome.tabs.sendMessage(tabId, msg)
      return true
    } catch (err) {
      // chrome://, Chrome Web Store, PDF viewer bawaan, dsb. memang tidak bisa.
      console.log("[EXT] overlay tidak bisa ditampilkan di tab", tabId, err.message)
      return false
    }
  }
}

async function notifyTabOverlay(payload, targetTabId = null) {
  try {
    const targets = new Set(overlayTabs.get(payload.id) || [])

    // Target eksplisit (mis. tab tempat user klik-kanan context menu).
    if (targetTabId != null) targets.add(targetTabId)

    // lastFocusedWindow, BUKAN currentWindow: di service worker
    // "currentWindow" tidak jelas dan sering mengembalikan array kosong.
    const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true })
    if (active?.id) targets.add(active.id)

    for (const tabId of targets) {
      const ok = await sendOverlay(tabId, payload)
      if (ok) {
        if (!overlayTabs.has(payload.id)) overlayTabs.set(payload.id, new Set())
        overlayTabs.get(payload.id).add(tabId)
      }
    }

    // Status final → bersihkan tracking agar Map tidak bocor memori.
    if (payload.status !== "processing") overlayTabs.delete(payload.id)
  } catch (err) {
    console.warn("[EXT] Gagal mengirim overlay ke tab:", err)
  }
}

// ─── Blob fallback ──────────────────────────────────────────────────────
/**
 * Helper fallback untuk mengambil Blob dari Chrome Download item
 * ketika fetch langsung ke URL gagal (mis. redirect sudah expired).
 */
async function getBlobFromDownloadId(downloadId) {
  return new Promise((resolve, reject) => {
    chrome.downloads.search({ id: Number(downloadId) }, async (items) => {
      if (!items || items.length === 0) {
        return reject(new Error("Download item tidak ditemukan"))
      }
      const item = items[0]
      try {
        const targetUrl = item.finalUrl || item.url
        const res = await fetch(targetUrl)
        const b = await res.blob()
        resolve(b)
      } catch (e) {
        reject(e)
      }
    })
  })
}

// ─── Pipeline utama ─────────────────────────────────────────────────────
/**
 * Pipeline utama: filter → fetch → upload → catat.
 * Filter dilakukan sebelum fetch supaya tidak buang bandwidth untuk
 * file yang pasti ditolak.
 *
 * Logging: setiap stage dicatat ke console dengan prefix ``[EXT]``
 * supaya gampang di-grep. Backend punya logging seragam — lihat
 * ``backend/app/modules/dokumen/router.py::upload_extension``.
 */
async function handleCompletedDownload(meta) {
  const t0 = Date.now()
  const cfg = await loadConfig()
  if (!cfg.autoArchive) {
    console.log("[EXT] skip: autoArchive off", meta.filename)
    return
  }
  if (!cfg.apiKey) {
    console.warn("[EXT] skip: no apiKey configured")
    return
  }

  // ── Filter ─────────────────────────────────────────────────────────
  if (shouldSkipUrl(meta.url, cfg.backendBaseUrl, meta.referrer)) {
    console.log("[EXT] skip: internal/self or null-origin blob url", meta.url, meta.referrer)
    return
  }

  // Aturan domain (daftar putih / blokir) — dicek sebelum fetch supaya
  // file dari situs yang diblokir tidak pernah dibaca.
  const verdict = evaluateDomain(meta.url, cfg.domainRules)
  if (verdict.action === "deny") {
    console.log("[EXT] skip: domain rule  reason=%s", verdict.reason)
    await recordUpload(
      {
        filename: meta.filename,
        url: meta.url,
        status: "ignored",
        reason: verdict.reason,
        ts: Date.now(),
      },
      "ignored",
    )
    return
  }

  if (meta.bytesTotal > MAX_FILE_SIZE_BYTES) {
    console.log(
      "[EXT] skip: oversize pre-fetch bytes=%d max=%d",
      meta.bytesTotal, MAX_FILE_SIZE_BYTES,
    )
    await recordUpload(
      {
        filename: meta.filename,
        url: meta.url,
        status: "ignored",
        reason: `> ${MAX_FILE_SIZE_BYTES / 1024 / 1024} MB`,
        ts: Date.now(),
      },
      "ignored",
    )
    return
  }

  // MIME pre-filter: tolak yang jelas-jelas bukan dokumen TANPA fetch
  // (hemat bandwidth). MIME octet-stream atau kosong diteruskan — nama
  // file asli baru ketauan setelah fetch Content-Disposition.
  const mimePre = preFilterMime(meta.mimeType)
  if (mimePre === "reject") {
    console.log(
      "[EXT] skip: non-document mime mime=%s filename=%s url=%s",
      meta.mimeType, meta.filename, meta.url,
    )
    return
  }

  // Installer/executable/arsip → jangan dibaca sama sekali. Dicek dari
  // nama file (Chrome sudah tahu dari Content-Disposition/path) dan dari
  // URL, SEBELUM fetch — supaya .exe/.msi/.apk tidak pernah masuk RAM.
  if (isBlockedExtension(meta.filename) || isBlockedExtension(meta.url)) {
    console.log(
      "[EXT] skip: blocked type filename=%s url=%s",
      meta.filename, meta.url,
    )
    return
  }

  // ── Fetch → Blob ───────────────────────────────────────────────────
  // ── Fetch → Blob ───────────────────────────────────────────────────
  let blob
  const tFetchStart = Date.now()
  try {
    if (isBlobUrl(meta.url)) {
      // <-- LANGSUNG AMBIL DARI TAB (tanpa fetch() yang pasti gagal di Service Worker)
      blob = await readBlobFromPage(meta.url, MAX_FILE_SIZE_BYTES)
      if (!blob) throw new Error("Blob tidak ditemukan di tab (sudah di-revoke?)")
    } else {
      const res = await fetch(meta.url, { credentials: "include" })
      if (!res.ok) {
        throw new Error(`Fetch HTTP ${res.status}`)
      }

      const ct = res.headers.get("content-type")
      if (ct) {
        const ctClean = ct.split(";")[0].trim().toLowerCase()
        if (ctClean && ctClean !== meta.mimeType) {
          console.log("[EXT] mime override: %s → %s", meta.mimeType, ctClean)
          meta.mimeType = ctClean
        }
      }

      if (needsBetterFilename(meta.filename, meta.mimeType)) {
        const cdName = parseFilenameFromContentDisposition(
          res.headers.get("content-disposition"),
        )
        if (cdName) {
          console.log("[EXT] filename override (CD): %s → %s", meta.filename, cdName)
          meta.filename = cdName
        } else {
          try {
            const urlPath = new URL(meta.url).pathname
            const urlBase = urlPath.split("/").pop()
            const urlDecoded = decodeURIComponent(urlBase || "")
            if (urlDecoded && /\.(pdf|png|jpe?g|gif|webp|bmp|tiff)$/i.test(urlDecoded)) {
              console.log("[EXT] filename override (URL): %s → %s", meta.filename, urlDecoded)
              meta.filename = urlDecoded
            }
          } catch (_) { /* URL tidak valid, abaikan */ }
        }
      }

      blob = await res.blob()
    }
  } catch (err) {
    console.warn(
      "[EXT] fetch failed in %ss url=%s err=%s",
      ((Date.now() - tFetchStart) / 1000).toFixed(2),
      meta.url,
      err.message,
    )
    try {
      blob = isBlobUrl(meta.url)
        ? await readBlobFromPage(meta.url, MAX_FILE_SIZE_BYTES)
        : await getBlobFromDownloadId(meta.id)
      if (!blob) throw new Error("blob tidak ditemukan di tab (sudah di-revoke?)")
    } catch (fallbackErr) {
      console.error("[EXT] Fetch & Fallback keduanya gagal:", fallbackErr.message)
      await recordUpload(
        {
          filename: meta.filename,
          url: meta.url,
          status: "failed",
          reason: `Gagal mengunduh file dari browser: ${err.message}`,
          ts: Date.now(),
        },
        "failed",
      )
      if (cfg.showNotifications) {
        notify(`Gagal mengambil file`, `${meta.filename} — ${err.message}`, "err")
      }
      return
    }
  }

  console.log(
    "[EXT] fetch ok in %ss  size=%d bytes  mime=%s",
    ((Date.now() - tFetchStart) / 1000).toFixed(2),
    blob.size,
    blob.type,
  )

  // Final whitelist check setelah filename + Content-Type akurat.
  if (!isAllowedFile({ mimeType: meta.mimeType, filename: meta.filename, url: meta.url })) {
    console.log(
      "[EXT] skip: post-fetch non-document mime=%s filename=%s",
      meta.mimeType, meta.filename,
    )
    return
  }

  // Guard signature: file bisa disamarkan jadi .pdf padahal isinya
  // executable. Dicek dari 16 byte pertama — cukup untuk memastikan
  // ini benar-benar dokumen sebelum dikirim ke server.
  const signature = detectMimeFromBytes(
    new Uint8Array(await blob.slice(0, 16).arrayBuffer()),
  )
  if (signature && !DOCUMENT_MIMES.has(signature)) {
    console.log(
      "[EXT] skip: blocked signature=%s filename=%s",
      signature, meta.filename,
    )
    return
  }

  // Re-cek ukuran aktual blob (fileSize dari onCreated bisa tidak akurat
  // untuk streamed responses).
  if (blob.size > MAX_FILE_SIZE_BYTES) {
    console.log(
      "[EXT] skip: post-fetch oversize size=%d max=%d",
      blob.size, MAX_FILE_SIZE_BYTES,
    )
    await recordUpload(
      {
        filename: meta.filename,
        url: meta.url,
        status: "ignored",
        reason: `> ${MAX_FILE_SIZE_BYTES / 1024 / 1024} MB (after fetch)`,
        ts: Date.now(),
      },
      "ignored",
    )
    return
  }

  // ── Upload + klasifikasi + notifikasi ──────────────────────────────
  // Dedupe: file dengan isi identik (hash sama) tidak boleh terupload
  // dua kali — entah itu file yang sama diunduh ulang, atau dokumen
  // yang sama dari beberapa portal.
  const hash = await sha256Hex(blob)
  const dupInQueue = await findByHash(hash)
  if (dupInQueue) {
    console.log("[EXT] skip: duplikat (sudah ada di antrean) filename=%s", meta.filename)
    await recordUpload(
      {
        filename: meta.filename,
        url: meta.url,
        status: "duplicate",
        reason: "File identik sudah ada di antrean.",
        ts: Date.now(),
      },
      "duplicate",
    )
    return
  }
  if (await isHashSeen(hash)) {
    console.log("[EXT] skip: duplikat (sudah pernah diarsipkan) filename=%s", meta.filename)
    await recordUpload(
      {
        filename: meta.filename,
        url: meta.url,
        status: "duplicate",
        reason: "File identik sudah pernah diarsipkan.",
        ts: Date.now(),
      },
      "duplicate",
    )
    return
  }

  await runArchive({
    blob,
    filename: meta.filename,
    mimeType: blob.type || meta.mimeType,
    url: meta.url,
    cfg,
    hash,
  })

  console.log(
    "[EXT] pipeline end  total=%ss  filename=%s",
    ((Date.now() - t0) / 1000).toFixed(2),
    meta.filename,
  )
}

/**
 * Tahap upload → klasifikasi → notifikasi.
 *
 * Dipakai oleh dua pemanggil: capture download otomatis, dan capture
 * dari URL (context menu / omni-box). Keduanya butuh perilaku identik
 * — upload yang sama, toast yang sama, pencatatan stats yang sama.
 *
 * `tabId` opsional — dipakai supaya toast "Memproses…" muncul di tab
 * tempat user memicu aksi (konteks menu), bukan tab acak.
 */
async function runArchive({ blob, filename, mimeType, url, cfg, tabId = null, taskId = null, hash = null }) {
  // Retry policy: 1x retry dengan delay 2s untuk NETWORK/timeout errors.
  // Tidak retry untuk ``accepted=false`` dari server (engine reject = final).
  // Backend sekarang sudah ada watchdog 25s di process_upload, jadi
  // kalau pun request di-cancel, server balas dengan accepted=false
  // reason=ocr_timeout — bukan network error.
  console.log(
    "[EXT] upload start  filename=%s  size=%d  mime=%s",
    filename, blob.size, blob.type || mimeType,
  )
  const tUploadStart = Date.now()
  const id = taskId || String(Date.now()) // Unique ID untuk toast di tab

  // Tampilkan toast "Memproses..." ke tab aktif (atau tab pemicu).
  if (cfg.showNotifications) {
    notifyTabOverlay({
      id,
      filename,
      status: "processing",
      message: "Mengunggah file & menjalankan OCR AI...",
    }, tabId)
  }

  let result = null
  // Upload + retry 1× untuk network/timeout errors.
  // Backend sudah watchdog 25s di process_upload, jadi kalau pun
  // engine ke-cancel, server balas dengan accepted=false
  // reason=ocr_timeout — bukan network error. Catch di sini
  // hanya untuk network failures (524/fetch abort/timeout).
  try {
    for (let attempt = 1; attempt <= 2; attempt++) {
      try {
        result = await uploadExtensionFile({
          baseUrl: cfg.backendBaseUrl,
          apiKey: cfg.apiKey,
          blob,
          filename,
          mimeType: blob.type || mimeType,
        })
        if (attempt === 2) {
          console.log("[EXT] upload retry sukses (attempt 2)")
        }
        break
      } catch (err) {
        const isRetryable = err.message?.match(
          /Failed to fetch|NetworkError|timeout|524|ETIMEDOUT|aborted/i
        )
        if (attempt === 1 && isRetryable) {
          console.warn(
            "[EXT] upload attempt 1 gagal (%s) — retry dalam 2s…",
            err.message,
          )
          await new Promise((r) => setTimeout(r, 2000))
          continue
        }
        // Either attempt 2 failed, or non-retryable error → propagate
        throw err
      }
    }
  } catch (err) {
    const uploadMs = Date.now() - tUploadStart
    console.error(
      "[EXT] upload failed (after retries) in %ss  err=%s",
      (uploadMs / 1000).toFixed(2),
      err.message,
    )

    // Error jaringan / server down → file masih aman di RAM, simpan ke
    // antrean offline (IndexedDB) supaya tidak hilang dan dikirim ulang
    // otomatis begitu koneksi kembali.
    if (isTransientError(err) && blob) {
      const queued = await enqueue({
        blob,
        filename,
        mimeType: blob.type || mimeType,
        url,
        hash,
        source: "auto",
      })
      await pruneQueue(cfg.queueMaxItems)
      console.log(
        "[EXT] masuk antrean offline  id=%s  duplicate=%s",
        queued.id, queued.duplicate,
      )
      await recordUpload(
        {
          filename,
          url,
          status: "queued",
          reason: "Menunggu koneksi — akan dikirim ulang otomatis.",
          ts: Date.now(),
          queueId: queued.id,
        },
        "queued",
      )
      await updateBadge()
      if (cfg.showNotifications) {
        notify(
          "Menunggu koneksi",
          `${filename} — disimpan di antrean offline, dikirim ulang otomatis.`,
          "warn",
        )
        notifyTabOverlay({
          id,
          filename,
          status: "queued",
          message: "Menunggu koneksi — masuk antrean offline.",
        }, tabId)
      }
      return { ok: false, status: "queued", reason: err.message, queueId: queued.id }
    }

    await recordUpload(
      {
        filename,
        url,
        status: "failed",
        reason: err.message,
        ts: Date.now(),
      },
      "failed",
    )
    if (cfg.showNotifications) {
      const looksLike524 = err.message?.match(/524|HTTP\/2|fail/i)
      const body = looksLike524
        ? `${filename} — server timeout (524). Periksa daftar dokumen: file mungkin tetap tersimpan.`
        : `${filename} — ${err.message}`
      notify(
        looksLike524 ? "Upload timeout (cek list dokumen)" : "Upload gagal",
        body,
        "err",
      )
      notifyTabOverlay({
        id,
        filename,
        status: "failed",
        message: err.message,
      }, tabId)
    }
    return { ok: false, status: "failed", reason: err.message }
  }

  const uploadMs = Date.now() - tUploadStart

  // ── Hasil upload ───────────────────────────────────────────────────
  if (result.accepted) {
    const doc = result.dokumen
    // Tandai fingerprint file supaya file identik berikutnya (mis. diunduh
    // ulang dari portal lain) tidak terupload dua kali.
    if (hash) await markHashSeen(hash)
    // Perbaikan: gunakan label_prediksi_nama sesuai schema DokumenOut backend
    const finalLabel = doc?.label_nama || doc?.label_prediksi_nama || "Tersimpan"
    const confPct = doc?.ocr_akurasi != null
      ? `${Math.round(doc.ocr_akurasi * 100)}%`
      : null
    console.log(
      "[EXT] upload ok in %ss  status=%s  label=%s  conf=%s  doc_id=%s",
      (uploadMs / 1000).toFixed(2),
      doc?.status || "?",
      finalLabel,
      confPct || "?",
      doc?.id,
    )
    await recordUpload(
      {
        filename: doc?.nama_file_asli || filename,
        url,
        status: "archived",
        reason: null,
        label: finalLabel,
        confidence: doc?.ocr_akurasi,
        documentId: doc?.id,
        statusFinal: doc?.status,
        ts: Date.now(),
      },
      "archived",
    )
    if (cfg.showNotifications) {
      // Ambang keyakinan lokal: dokumen yang keyakinannya di bawah
      // ambang dianggap "perlu perhatian" walau server sudah storing.
      const belowThreshold =
        doc?.ocr_akurasi != null && doc.ocr_akurasi < (cfg.minConfidence ?? 0.5)
      const needsReview = doc?.status === "PERLU_TINJAUAN" || belowThreshold
      const title = needsReview
        ? `Perlu tinjauan · ${finalLabel}`
        : `✓ Tersimpan · ${finalLabel}`
      const body = confPct
        ? `${filename} (keyakinan ${confPct}%)`
        : filename
      const buttons = needsReview
        ? [{ title: "Buka" }, { title: "Tinjau" }]
        : [{ title: "Buka Arsip Pintar" }]
      notify(title, body, needsReview ? "warn" : "ok", buttons, {
        path: needsReview ? "/unggah" : "/dokumen",
        filename,
      })
      notifyTabOverlay({
        id,
        filename: doc?.nama_file_asli || filename,
        status: doc?.status === "PERLU_TINJAUAN" ? "PERLU_TINJAUAN" : "archived",
        label: finalLabel,
        confidence: doc?.ocr_akurasi,
      }, tabId)
    }
    return { ok: true, status: "archived", doc }
  }

  // Pisahkan antara penolakan aturan/AI (ignored) dan kendala teknis (failed)
  const reasonText = result.reason || "Dokumen tidak termasuk kategori akademik."
  const isTechnicalFailure = /waktu pemrosesan|penyimpanan server|mengompresi/i.test(reasonText)
  const entryStatus = isTechnicalFailure ? "failed" : "ignored"

  console.log(
    "[EXT] upload %s in %ss  reason=%s",
    entryStatus,
    (uploadMs / 1000).toFixed(2),
    reasonText,
  )
  await recordUpload(
    {
      filename,
      url,
      status: entryStatus,
      reason: reasonText,
      ts: Date.now(),
    },
    entryStatus,
  )

  // Dokumen yang ditolak AI sudah "pernah ditemukan" — jangan kirim
  // file identik lagi, hasilnya pasti sama.
  if (entryStatus === "ignored" && hash) await markHashSeen(hash)

  if (cfg.showNotifications) {
    if (isTechnicalFailure) {
      notify("Arsip Gagal", `${filename} — ${reasonText}`, "err")
      notifyTabOverlay({
        id,
        filename,
        status: "failed",
        message: reasonText,
      }, tabId)
    } else {
      // Tutup toast "Memproses" diam-diam untuk dokumen yang diabaikan
      notifyTabOverlay({ id, status: "ignored" }, tabId)
    }
  }

  return { ok: false, status: entryStatus, reason: reasonText }
}

// ─── Antrean offline ─────────────────────────────────────────────────────
/**
 * Apakah error ini "sementara" (jaringan/timeout/server busy) sehingga
 * layak dicoba ulang nanti?
 *
 * Error 4xx (401 API key salah, 413 file kegedean, 422 tidak valid)
 * TIDAK sementara — file itu akan gagal terus, jadi jangan mengabadikan
 * antrean.
 */
function isTransientError(err) {
  const status = err?.status
  if (typeof status === "number") {
    if (status === 408 || status === 425 || status === 429) return true
    if (status >= 500) return true
    if (status >= 400) return false
  }
  const msg = String(err?.message || "")
  return /Failed to fetch|NetworkError|network|timeout|timed out|ETIMEDOUT|ECONNRESET|ECONNREFUSED|524|502|503|504|abort/i.test(
    msg,
  )
}

/**
 * Upload satu entri antrean offline.
 *
 * Return { ok, status: "archived"|"ignored"|"failed"|"queued", reason? }
 *   - "queued" → error sementara (jaringan), entri TETAP di antrean.
 */
async function uploadQueueItem(item, cfg) {
  let result
  try {
    result = await uploadExtensionFile({
      baseUrl: cfg.backendBaseUrl,
      apiKey: cfg.apiKey,
      blob: item.blob,
      filename: item.filename,
      mimeType: item.mimeType,
    })
  } catch (err) {
    if (isTransientError(err)) {
      // Masih offline — entri tetap di antrean, coba lagi nanti.
      await updateItem(item.id, {
        attempts: (item.attempts || 0) + 1,
        lastError: err.message,
      })
      return { ok: false, status: "queued", reason: err.message, transient: true }
    }
    // Error permanen (API key salah dsb) — buang dari antrean dan catat.
    await deleteItem(item.id)
    await recordUpload(
      {
        filename: item.filename,
        url: item.url,
        status: "failed",
        reason: err.message,
        ts: Date.now(),
      },
      "failed",
    )
    return { ok: false, status: "failed", reason: err.message }
  }

  // Server menerima (atau menolak secara final) file ini.
  await deleteItem(item.id)
  if (result.accepted) {
    const doc = result.dokumen
    const label = doc?.label_nama || doc?.label_prediksi_nama || "Tersimpan"
    if (item.hash) await markHashSeen(item.hash)
    await recordUpload(
      {
        filename: doc?.nama_file_asli || item.filename,
        url: item.url,
        status: "archived",
        reason: null,
        label,
        confidence: doc?.ocr_akurasi,
        documentId: doc?.id,
        statusFinal: doc?.status,
        ts: Date.now(),
      },
      "archived",
    )
    return { ok: true, status: "archived", doc, label }
  }

  const reason = result.reason || "Dokumen tidak termasuk kategori akademik."
  await recordUpload(
    {
      filename: item.filename,
      url: item.url,
      status: "ignored",
      reason,
      ts: Date.now(),
    },
    "ignored",
  )
  return { ok: false, status: "ignored", reason }
}

/**
 * Kirim semua file yang tertahan di antrean offline.
 *
 * Dipanggil dari alarm (setiap menit), dari tombol "Kirim ulang" di
 * popup, dan setelah batch upload. Kalau jaringan masih mati, proses
 * berhenti di file pertama yang gagal dan sisanya menunggu giliran.
 */
async function processQueue() {
  const cfg = await loadConfig()
  if (!cfg.apiKey) return { processed: 0, remaining: 0 }

  const items = await listQueue()
  if (!items.length) {
    await updateBadge()
    return { processed: 0, remaining: 0 }
  }

  console.log("[EXT] proses antrean offline: %d file", items.length)
  let processed = 0

  for (const item of items) {
    const res = await uploadQueueItem(item, cfg)
    if (res.transient) {
      console.warn("[EXT] antrean tertunda (masih offline): %s", res.reason)
      break
    }
    processed++
    if (res.status === "archived" && cfg.showNotifications) {
      notify("✓ Tersimpan · Antrean offline", `${item.filename} — ${res.label}`, "ok")
    }
  }

  await updateBadge()
  const remaining = await countQueue()
  return { processed, remaining }
}

/**
 * Perbarui badge ikon extension dengan jumlah file yang masih tertahan
 * di antrean offline.
 */
async function updateBadge() {
  try {
    const n = await countQueue()
    const text = n > 0 ? String(n) : ""
    await chrome.action.setBadgeText({ text })
    await chrome.action.setBadgeBackgroundColor({ color: "#b45309" })
  } catch (_) {
    /* badge tidak didukung di beberapa konteks */
  }
}

// ─── Capture dari URL (context menu / omni-box / popup) ─────────────────
/**
 * Alur "Simpan ke Arsip Pintar" — user memberi URL (klik-kanan link,
 * ketik di address bar, atau paste di popup), extension mengambil
 * filenya lalu mengirim ke backend untuk diklasifikasi.
 *
 * Bedanya dengan auto-download: ini AKSI EKSPLIT, jadi hasilnya selalu
 * dilaporkan ke user (toast di tab + notifikasi), termasuk saat file
 * ditolak. Yang tetap diam hanya file terblokir (exe/msi/apk) dan
 * URL internal — sesuai permintaan "jangan dibaca, silent ignore".
 */
async function handleCaptureUrl(rawUrl, tabId = null) {
  const t0 = Date.now()
  const cfg = await loadConfig()

  if (!cfg.apiKey) {
    notify("Belum dikonfigurasi", "Isi API Key di halaman Settings extension.", "err")
    return
  }

  const { url, note } = normalizeUrl(rawUrl)
  if (!url) {
    notify("URL tidak valid", "Masukkan URL lengkap (http/https).", "err")
    return
  }
  if (note) console.log("[EXT] %s", note)

  // Jangan pernah capture URL milik aplikasi kita sendiri atau skema
  // internal browser — itu bukan dokumen eksternal.
  if (shouldSkipUrl(url, cfg.backendBaseUrl, "")) {
    console.log("[EXT] capture skip: internal url=%s", url)
    notify("URL tidak diarsipkan", "URL internal aplikasi ini tidak perlu diarsipkan.", "err")
    return
  }

  // Aturan domain berlaku juga untuk capture manual.
  const verdict = evaluateDomain(url, cfg.domainRules)
  if (verdict.action === "deny") {
    console.log("[EXT] capture skip: domain rule  reason=%s", verdict.reason)
    notify("URL tidak diarsipkan", verdict.reason, "err")
    return
  }

  // Satu task ID untuk seluruh alur — toast di tab berubah status
  // (mengambil → memproses → selesai) alih-alih menumpuk toast baru.
  const taskId = `cap-${Date.now()}`

  console.log("[EXT] capture start  url=%s  tab=%s", url, tabId ?? "-")

  if (cfg.showNotifications) {
    notifyTabOverlay({
      id: taskId,
      filename: url,
      status: "processing",
      message: "Mengambil file dari URL...",
    }, tabId)
  }

  const result = await captureUrlToBlob({ url, tabId })

  if (result.error) {
    await reportCaptureError(result, url, cfg, tabId, taskId)
    return
  }

  console.log(
    "[EXT] capture fetched  filename=%s  size=%d  mime=%s",
    result.filename, result.blob.size, result.mimeType,
  )

  // Dedupe berbasis fingerprint isi file.
  const hash = await sha256Hex(result.blob)
  if ((await findByHash(hash)) || (await isHashSeen(hash))) {
    console.log("[EXT] capture skip: duplikat  url=%s", url)
    await recordUpload(
      {
        filename: result.filename,
        url,
        status: "duplicate",
        reason: "File identik sudah pernah diarsipkan.",
        ts: Date.now(),
      },
      "duplicate",
    )
    notify("Sudah ada", `${result.filename} identik dengan file yang sudah diarsipkan.`, "warn")
    return
  }

  const outcome = await runArchive({
    blob: result.blob,
    filename: result.filename,
    mimeType: result.mimeType,
    url,
    cfg,
    tabId,
    taskId,
    hash,
  })

  console.log(
    "[EXT] capture end  total=%ss  status=%s",
    ((Date.now() - t0) / 1000).toFixed(2),
    outcome.status,
  )
}

/**
 * Laporkan kegagalan capture ke user.
 *
 * `silent: true` = file terblokir / tipe tidak didukung / kebesaran.
 * Untuk aksi eksplisit, user perlu tahu kenapa tidak ada yang terjadi —
 * tapi installer/executable tidak boleh dibaca, jadi pesannya singkat.
 */
async function reportCaptureError(result, url, cfg, tabId, taskId) {
  const messages = {
    blocked_type: "Tipe file ini tidak didukung (installer/executable) dan tidak diarsipkan.",
    unsupported_type: "Tipe file ini bukan PDF atau gambar, jadi tidak diarsipkan.",
    oversize: `Ukuran file melebihi batas ${MAX_FILE_SIZE_BYTES / 1024 / 1024} MB.`,
    forbidden: "Server menolak akses ke file ini (perlu login).",
    fetch_failed: "Gagal mengambil file dari URL tersebut.",
    http_error: "Server mengembalikan error saat mengambil file.",
  }
  const text = messages[result.error] || "Gagal mengarsipkan URL ini."

  console.log("[EXT] capture error  type=%s  msg=%s", result.error, result.message ?? "-")

  // Jangan catat ke recentUploads — ini bukan upload yang gagal, hanya
  // URL yang tidak memenuhi syarat.
  if (cfg.showNotifications) {
    notify("Tidak diarsipkan", text, "err")
    notifyTabOverlay({
      id: taskId,
      filename: url,
      status: "failed",
      message: text,
    }, tabId)
  }
}

// ─── Context menu ────────────────────────────────────────────────────────
/**
 * Menu klik-kanan "Simpan ke Arsip Pintar".
 *
 * Muncul di link dan gambar. `documentUrlPatterns` dibatasi ke http/https
 * supaya tidak muncul di halaman internal browser.
 */
const CONTEXT_MENU_ID = "ap-save-to-arsip"

function createContextMenu() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: CONTEXT_MENU_ID,
      title: "Simpan ke Arsip Pintar",
      contexts: ["link", "image"],
      documentUrlPatterns: ["http://*/*", "https://*/*"],
    })
  })
}

chrome.runtime.onInstalled.addListener(() => {
  createContextMenu()
})

chrome.runtime.onStartup.addListener(() => {
  createContextMenu()
})

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== CONTEXT_MENU_ID) return
  const target = info.linkUrl || info.srcUrl
  if (!target) return
  handleCaptureUrl(target, tab?.id ?? null).catch((err) => {
    console.error("[EXT] capture error:", err)
  })
})

// ─── Omni-box ────────────────────────────────────────────────────────────
/**
 * Keyword "arsip" di address bar. User ketik: arsip <url>
 *
 * Chrome bisa mengirim teks lengkap ("arsip https://…") atau hanya
 * sisanya, tergantung versi — jadi keyword-nya di-strip di sini kalau
 * masih menempel.
 */
chrome.omnibox.onInputEntered.addListener((text) => {
  const url = stripOmniboxKeyword(text)
  if (!url) return
  handleCaptureUrl(url, null).catch((err) => {
    console.error("[EXT] omnibox capture error:", err)
  })
})

chrome.omnibox.onInputChanged.addListener((text, suggest) => {
  const url = stripOmniboxKeyword(text)
  suggest([
    {
      description: url
        ? "Simpan ke Arsip Pintar"
        : "Ketik URL PDF atau gambar untuk diarsipkan",
      text: url,
    },
  ])
})

function stripOmniboxKeyword(text) {
  const trimmed = String(text || "").trim()
  return trimmed.replace(/^arsip\s+/i, "").trim()
}

// ─── Notifikasi OS ──────────────────────────────────────────────────────
/**
 * Buat notifikasi Chrome. ``kind`` menentukan icon:
 *   - "ok"  → sukses upload
 *   - "err" → gagal
 *   - "warn"→ perlu tinjauan
 *
 * Karena notifikasi OS butuh permission dan sering dinonaktifkan user,
 * untuk case paling penting (sukses upload) kita juga render banner
 * in-popup — lihat ``popup.js::render()``.
 */
/**
 * Metadata notifikasi yang masih hidup → konteks (nama file, url).
 * Dipakai saat user mengeklik notifikasi atau tombolnya.
 */
const notificationMeta = new Map()

/**
 * Buka halaman web Arsip Pintar di tab baru.
 * `path` relatif terhadap origin backend, mis. "/dokumen" atau "/unggah".
 */
async function openWebApp(path = "/dokumen") {
  const cfg = await loadConfig()
  const base = (cfg.backendBaseUrl || "").replace(/\/+$/, "")
  if (!base) return
  try {
    await chrome.tabs.create({ url: `${base}${path}` })
  } catch (err) {
    console.warn("[EXT] gagal membuka web app:", err)
  }
}

/**
 * Buat notifikasi Chrome. ``kind`` menentukan icon:
 *   - "ok"  → sukses upload
 *   - "err" → gagal
 *   - "warn"→ perlu tinjauan / antrean offline
 *
 * ``buttons`` maksimal 2 tombol (limit Chrome). Tombol yang diberikan
 * akan membuka web app — karena action yang butuh JWT (mis. konfirmasi
 * label) tidak bisa dilakukan dari extension yang memakai API key.
 *
 * Karena notifikasi OS butuh permission dan sering dinonaktifkan user,
 * untuk case paling penting (sukses upload) kita juga render banner
 * in-popup — lihat ``popup.js::render()``.
 */
function notify(title, body, kind = "ok", buttons = [], meta = null) {
  const iconMap = {
    ok: "icons/icon-128.png",
    err: "icons/icon-128.png",
    warn: "icons/icon-128.png",
  }
  try {
    const options = {
      type: "basic",
      iconUrl: iconMap[kind] || iconMap.ok,
      title,
      message: body || "",
      silent: kind === "ok", // silent untuk sukses supaya tidak berisik saat batch
    }
    if (buttons && buttons.length) options.buttons = buttons.slice(0, 2)

    chrome.notifications.create(options, (notifId) => {
      // Auto-clear supaya tidak numpuk di notification center.
      if (chrome.runtime.lastError) return
      if (meta) notificationMeta.set(notifId, meta)
      const ttl = kind === "ok" ? 5000 : 12000
      setTimeout(() => {
        chrome.notifications.clear(notifId, () => {})
        notificationMeta.delete(notifId)
      }, ttl)
    })
  } catch (err) {
    console.warn("[EXT] notification failed:", err)
  }
}

// Klik notifikasi → buka Arsip Pintar.
chrome.notifications.onClicked.addListener((notifId) => {
  const meta = notificationMeta.get(notifId)
  notificationMeta.delete(notifId)
  openWebApp(meta?.path || "/dokumen")
})

// Klik tombol notifikasi.
//   index 0 → buka daftar dokumen
//   index 1 → buka antrean "perlu ditinjau" (konfirmasi label dilakukan
//              di web app, karena endpoint konfirmasi butuh JWT)
chrome.notifications.onButtonClicked.addListener((notifId, buttonIndex) => {
  const meta = notificationMeta.get(notifId)
  notificationMeta.delete(notifId)
  openWebApp(buttonIndex === 1 ? "/unggah" : meta?.path || "/dokumen")
})

// ─── Helpers ────────────────────────────────────────────────────────────
/**
 * MIME pre-filter sebelum fetch — hemat bandwidth dengan menolak tipe
 * yang jelas-jelas non-dokumen (video/audio/zip/installer).
 *
 * Return:
 *   "allow" — MIME eksplisit di whitelist, lanjut fetch
 *   "maybe" — MIME kosong/octet-stream, lanjut fetch (butuh Content-Disposition)
 *   "reject"— MIME eksplisit non-dokumen, skip tanpa fetch
 */
function preFilterMime(mimeType) {
  const m = (mimeType || "").toLowerCase().trim()
  if (!m) return "maybe"
  if (m === "application/octet-stream" || m === "binary/octet-stream") return "maybe"
  if (m.startsWith("application/pdf") || m.startsWith("image/")) return "allow"
  return "reject"
}

// ─── Message router (popup → background) ────────────────────────────────
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return

  if (msg.type === "AP_TEST_CONNECTION") {
    ;(async () => {
      const cfg = await loadConfig()
      try {
        const me = await testConnection({ baseUrl: cfg.backendBaseUrl, apiKey: cfg.apiKey })
        sendResponse({ ok: true, user: me })
      } catch (err) {
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true // async response
  }

  if (msg.type === "AP_GET_STATUS") {
    ;(async () => {
      const cfg = await loadConfig()
      const queued = await countQueue()
      sendResponse({ ok: true, config: cfg, queued })
    })()
    return true
  }

  if (msg.type === "AP_QUEUE_LIST") {
    ;(async () => {
      try {
        const items = await listQueue()
        // Blob tidak bisa diserialisasi lewat messaging — kirim
        // metadata saja.
        const meta = items.map((it) => ({
          id: it.id,
          filename: it.filename,
          size: it.size,
          url: it.url,
          createdAt: it.createdAt,
          attempts: it.attempts || 0,
          lastError: it.lastError || null,
        }))
        sendResponse({ ok: true, items: meta })
      } catch (err) {
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  if (msg.type === "AP_QUEUE_RETRY") {
    ;(async () => {
      try {
        const res = await processQueue()
        sendResponse({ ok: true, ...res })
      } catch (err) {
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  if (msg.type === "AP_QUEUE_CLEAR") {
    ;(async () => {
      try {
        await clearQueue()
        await updateBadge()
        sendResponse({ ok: true })
      } catch (err) {
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  // Dipanggil setelah popup|enqueue batch file ke IndexedDB.
  if (msg.type === "AP_PROCESS_QUEUE") {
    ;(async () => {
      try {
        const res = await processQueue()
        sendResponse({ ok: true, ...res })
      } catch (err) {
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  // Upload satu entri antrean (dipakai popup untuk upload massal).
  // Blob-nya sudah ada di IndexedDB — jadi tidak perlu diserialisasi
  // lewat messaging.
  if (msg.type === "AP_UPLOAD_QUEUE_ITEM") {
    ;(async () => {
      try {
        const cfg = await loadConfig()
        const item = await getItem(msg.id)
        if (!item) {
          sendResponse({ ok: false, error: "Item antrean tidak ditemukan" })
          return
        }
        const res = await uploadQueueItem(item, cfg)
        await updateBadge()
        sendResponse({ ok: true, ...res })
      } catch (err) {
        console.error("[EXT] upload queue item error:", err)
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  // Dari content script pemindai halaman portal.
  if (msg.type === "AP_SCANNER_CAPTURE") {
    ;(async () => {
      try {
        const tabId = sender?.tab?.id ?? msg.tabId ?? null
        await handleCaptureUrl(msg.url, tabId)
        sendResponse({ ok: true })
      } catch (err) {
        console.error("[EXT] scanner capture error:", err)
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  // Data sisi server untuk popup: kuota + antrian perlu tinjauan.
  if (msg.type === "AP_SERVER_INFO") {
    ;(async () => {
      const cfg = await loadConfig()
      if (!cfg.apiKey) {
        sendResponse({ ok: false, error: "API key belum diisi" })
        return
      }
      try {
        const [storage, review] = await Promise.all([
          fetchStorageStat({ baseUrl: cfg.backendBaseUrl, apiKey: cfg.apiKey }).catch(
            () => null,
          ),
          fetchReviewQueue({ baseUrl: cfg.backendBaseUrl, apiKey: cfg.apiKey }).catch(
            () => null,
          ),
        ])
        sendResponse({ ok: true, storage, review })
      } catch (err) {
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }

  if (msg.type === "AP_OPEN_WEB") {
    ;(async () => {
      await openWebApp(msg.path || "/dokumen")
      sendResponse({ ok: true })
    })()
    return true
  }

  if (msg.type === "AP_CLEAR_HISTORY") {
    ;(async () => {
      await resetStats()
      await saveConfig({ recentUploads: [] })
      sendResponse({ ok: true })
    })()
    return true
  }

  if (msg.type === "AP_CAPTURE_URL") {
    ;(async () => {
      try {
        await handleCaptureUrl(msg.url, msg.tabId ?? null)
        sendResponse({ ok: true })
      } catch (err) {
        console.error("[EXT] capture error:", err)
        sendResponse({ ok: false, error: err.message })
      }
    })()
    return true
  }
})

// ─── Alarm housekeeping ────────────────────────────────────────────────
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "ap-housekeeping") {
    // Placeholder: kalau nanti mau prune recent uploads > 7 hari,
    // lakukan di sini. Saat ini no-op.
    console.log("[arsip-pintar] housekeeping tick")
  }
  if (alarm.name === "ap-queue-retry") {
    // Kirim ulang file yang tertahan di antrean offline.
    loadConfig()
      .then((cfg) => {
        if (!cfg.queueAutoRetry) return null
        return processQueue()
      })
      .catch((err) => console.warn("[EXT] retry antrean gagal:", err))
  }
})

// ─── Keyboard shortcut ──────────────────────────────────────────────────
/**
 * Shortcut didefinisikan di manifest.json (bagian "commands").
 * Shortcut tidak butuh permission tambahan.
 */
chrome.commands?.onCommand.addListener(async (command) => {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true })

  if (command === "archive-tab") {
    if (!tab?.url) return
    handleCaptureUrl(tab.url, tab.id ?? null).catch((err) =>
      console.error("[EXT] shortcut archive-tab error:", err),
    )
    return
  }

  if (command === "scan-page") {
    if (!tab?.id) return
    try {
      await chrome.tabs.sendMessage(tab.id, { type: "AP_SCANNER_TOGGLE" })
    } catch (_) {
      // Content script belum terpasang di tab ini (mis. halaman di-load
      // sebelum extension aktif) — inject manual lalu kirim ulang.
      try {
        await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          files: ["src/scanner.js"],
        })
        await chrome.tabs.sendMessage(tab.id, { type: "AP_SCANNER_TOGGLE" })
      } catch (err) {
        console.warn("[EXT] shortcut scan-page gagal:", err.message)
      }
    }
    return
  }

  if (command === "retry-queue") {
    processQueue()
      .then((r) => console.log("[EXT] shortcut retry-queue:", r))
      .catch((err) => console.warn("[EXT] retry queue gagal:", err))
  }
})