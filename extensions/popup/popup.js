/**
 * Popup controller.
 *
 * Lifecycle: halaman popup di-reload setiap kali icon di-click (MV3),
 * jadi tiap open kita load fresh state dari chrome.storage, render UI,
 * lalu attach listeners.
 */

import { loadConfig, saveConfig, onConfigChanged } from "../src/storage.js"

const $ = (sel) => document.querySelector(sel)

const els = {
  statusLine: $("#status-line"),
  statusDot: $("#status-dot"),
  statsBlock: $("#stats-block"),
  statArchived: $("#stat-archived"),
  statIgnored: $("#stat-ignored"),
  statFailed: $("#stat-failed"),
  emptyConfig: $("#empty-config"),
  configuredActions: $("#configured-actions"),
  recentSection: $("#recent-section"),
  recentList: $("#recent-list"),
  toggleAuto: $("#toggle-auto"),
  toggleNotif: $("#toggle-notif"),
  btnOpenOptions: $("#btn-open-options"),
  btnOptionsFooter: $("#btn-options-footer"),
  btnTest: $("#btn-test"),
  btnClearHistory: $("#btn-clear-history"),
  captureSection: $("#capture-section"),
  captureUrl: $("#capture-url"),
  btnCapture: $("#btn-capture"),
  captureError: $("#capture-error"),
  // In-popup banner untuk upload yang baru saja selesai (workaround
  // untuk OS notification yang sering dinonaktifkan oleh user Windows
  // / Linux). Tidak butuh permission OS — pakai DOM biasa.
  newUploadToast: $("#new-upload-toast"),
  newUploadTitle: $("#new-upload-title"),
  newUploadMeta: $("#new-upload-meta"),
  newUploadClose: $("#new-upload-close"),
}

let unsubStorage = null

document.addEventListener("DOMContentLoaded", async () => {
  await render()

  // Re-render ketika background update storage (mis. setelah upload).
  unsubStorage = onConfigChanged(() => render())

  // Cleanup ketika popup ditutup.
  window.addEventListener("unload", () => {
    if (unsubStorage) unsubStorage()
  })

  // ── Listeners ────────────────────────────────────────────────
  els.btnOpenOptions.addEventListener("click", openOptions)
  els.btnOptionsFooter.addEventListener("click", openOptions)

  els.toggleAuto.addEventListener("change", async (e) => {
    await saveConfig({ autoArchive: e.target.checked })
  })
  els.toggleNotif.addEventListener("change", async (e) => {
    await saveConfig({ showNotifications: e.target.checked })
  })

  els.btnTest.addEventListener("click", testConnection)
  els.btnClearHistory.addEventListener("click", clearHistory)

  els.newUploadClose.addEventListener("click", hideNewUploadToast)
  els.btnCapture.addEventListener("click", captureFromUrl)
  els.captureUrl.addEventListener("keydown", (e) => {
    if (e.key === "Enter") captureFromUrl()
  })
})

/**
 * Tampilkan banner in-popup untuk upload terbaru. Banner muncul cuma
 * untuk entry paling atas (paling baru) yang umurnya <= 30 detik —
 * supaya tidak mun kembali untuk upload lama yang sudah lewat
 * pembukaan popup.
 */
const NEW_UPLOAD_WINDOW_MS = 30_000
function renderNewUploadToast(cfg) {
  const newest = cfg.recentUploads?.[0]
  if (!newest || newest.status !== "archived") {
    hideNewUploadToast()
    return
  }
  const ageMs = Date.now() - (newest.ts || 0)
  if (ageMs > NEW_UPLOAD_WINDOW_MS) {
    hideNewUploadToast()
    return
  }
  els.newUploadTitle.textContent =
    newest.statusFinal === "PERLU_TINJAUAN"
      ? "Perlu tinjauan"
      : "Berkas baru tersimpan"
  const confPct =
    newest.confidence != null
      ? ` · ${Math.round(newest.confidence * 100)}%`
      : ""
  els.newUploadMeta.textContent =
    `${newest.filename || "(tanpa nama)"}` +
    (newest.label ? ` → ${newest.label}` : "") +
    confPct
  els.newUploadToast.hidden = false
}

function hideNewUploadToast() {
  els.newUploadToast.hidden = true
}

async function render() {
  const cfg = await loadConfig()

  // ── Status header ───────────────────────────────────
  if (!cfg.apiKey) {
    setStatus("Belum dikonfigurasi", "err")
    els.emptyConfig.hidden = false
    els.configuredActions.hidden = true
    els.recentSection.hidden = true
    els.statsBlock.hidden = true
    els.captureSection.hidden = true
    hideNewUploadToast()
    return
  }
  els.emptyConfig.hidden = true
  els.configuredActions.hidden = false
  els.recentSection.hidden = false
  els.statsBlock.hidden = false
  els.captureSection.hidden = false

  // Cek apakah autoArchive off → tampilkan indikator.
  if (!cfg.autoArchive) {
    setStatus(`Auto-archive off · ${shortHost(cfg.backendBaseUrl)}`, "warn")
  } else {
    setStatus(`Aktif · ${shortHost(cfg.backendBaseUrl)}`, "ok")
  }

  els.toggleAuto.checked = cfg.autoArchive
  els.toggleNotif.checked = cfg.showNotifications

  // ── Stats ─────────────────────────────────────────────
  els.statArchived.textContent = String(cfg.stats.archivedCount)
  els.statIgnored.textContent = String(cfg.stats.ignoredCount)
  els.statFailed.textContent = String(cfg.stats.failedCount)

  // ── In-popup success banner ──────────────────────────
  renderNewUploadToast(cfg)

  // ── Recent uploads ───────────────────────────────────
  renderRecent(cfg.recentUploads)
}

function renderRecent(items) {
  els.recentList.innerHTML = ""
  if (!items || items.length === 0) {
    const li = document.createElement("li")
    li.style.color = "var(--muted-foreground)"
    li.style.textAlign = "center"
    li.style.padding = "16px 6px"
    li.textContent = "Belum ada aktivitas"
    els.recentList.appendChild(li)
    return
  }
  for (const it of items.slice(0, 12)) {
    const li = document.createElement("li")
    const name = document.createElement("div")
    name.className = "ap-recent-name"
    name.textContent = it.filename || "(tanpa nama)"

    const meta = document.createElement("div")
    meta.className = "ap-recent-meta"
    const tag = document.createElement("span")
    tag.className = `ap-tag ap-tag--${it.status}`
    tag.textContent = statusLabel(it.status)
    meta.appendChild(tag)

    const ts = document.createElement("span")
    ts.textContent = formatRelative(it.ts)
    meta.appendChild(ts)

    if (it.label) {
      const lbl = document.createElement("span")
      lbl.textContent = `· ${it.label}`
      meta.appendChild(lbl)
    }

    li.appendChild(name)
    li.appendChild(meta)

    // Tampilkan pesan alasan yang seragam dari backend jika diabaikan/gagal
    if ((it.status === "ignored" || it.status === "failed") && it.reason) {
      const reasonEl = document.createElement("div")
      reasonEl.style.fontSize = "11px"
      reasonEl.style.color = "var(--muted-foreground)"
      reasonEl.style.marginTop = "3px"
      reasonEl.style.lineHeight = "1.35"
      reasonEl.textContent = it.reason
      li.appendChild(reasonEl)
    }

    els.recentList.appendChild(li)
  }
}

function setStatus(text, kind) {
  els.statusLine.textContent = text
  els.statusDot.className = "ap-dot"
  if (kind === "ok") els.statusDot.classList.add("ap-dot--ok")
  else if (kind === "warn") els.statusDot.classList.add("ap-dot--warn")
  else if (kind === "err") els.statusDot.classList.add("ap-dot--err")
}

function statusLabel(status) {
  if (status === "archived") return "Tersimpan"
  if (status === "ignored") return "Abaikan"
  if (status === "failed") return "Gagal"
  return status
}

function formatRelative(ts) {
  if (!ts) return ""
  const diff = Date.now() - ts
  if (diff < 60_000) return "baru saja"
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} mnt lalu`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} jam lalu`
  return new Date(ts).toLocaleDateString("id-ID")
}

function shortHost(url) {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

function openOptions() {
  chrome.runtime.openOptionsPage()
}

async function testConnection() {
  const original = els.btnTest.textContent
  els.btnTest.disabled = true
  els.btnTest.textContent = "Menguji…"
  try {
    const res = await chrome.runtime.sendMessage({ type: "AP_TEST_CONNECTION" })
    if (res?.ok) {
      const name = res.user?.nama || res.user?.email || "User"
      flash(`Tersambung sebagai ${name}`)
    } else {
      flash(`Gagal: ${res?.error || "tidak diketahui"}`, true)
    }
  } catch (err) {
    flash(`Error: ${err.message}`, true)
  } finally {
    els.btnTest.disabled = false
    els.btnTest.textContent = original
  }
}

async function clearHistory() {
  if (!confirm("Bersihkan semua statistik dan aktivitas terakhir?")) return
  await chrome.runtime.sendMessage({ type: "AP_CLEAR_HISTORY" })
}

/**
 * Kirim URL ke background untuk diambil, diklasifikasi, dan diarsipkan.
 *
 * Popup tidak menutup sendiri supaya user bisa lihat hasilnya. Status
 * akhir (berhasil / ditolak) muncul lewat toast overlay di tab dan
 * notifikasi OS; baris "Aktivitas Terakhir" di popup juga ter-update.
 */
async function captureFromUrl() {
  const url = els.captureUrl.value.trim()
  els.captureError.hidden = true

  if (!url) {
    showCaptureError("Masukkan URL terlebih dahulu.")
    return
  }

  els.btnCapture.disabled = true
  els.btnCapture.textContent = "Mengambil…"

  try {
    await chrome.runtime.sendMessage({ type: "AP_CAPTURE_URL", url })
    els.captureUrl.value = ""
    flash("URL dikirim, sedang diproses")
  } catch (err) {
    showCaptureError(err.message || "Gagal mengirim URL.")
  } finally {
    els.btnCapture.disabled = false
    els.btnCapture.textContent = "Arsipkan"
  }
}

function showCaptureError(message) {
  els.captureError.textContent = message
  els.captureError.hidden = false
}

/**
 * Flash pesan singkat di status line selama 4 detik.
 */
let flashTimer = null
function flash(text, isError = false) {
  const prev = els.statusLine.textContent
  const prevClass = els.statusDot.className
  els.statusLine.textContent = text
  els.statusDot.className = "ap-dot"
  if (isError) els.statusDot.classList.add("ap-dot--err")
  else els.statusDot.classList.add("ap-dot--ok")
  clearTimeout(flashTimer)
  flashTimer = setTimeout(() => {
    els.statusLine.textContent = prev
    els.statusDot.className = prevClass
  }, 4000)
}
