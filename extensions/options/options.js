/**
 * Options page controller.
 *
 * Halaman ini MUAT saat user klik "Settings" dari popup, atau buka
 * chrome://extensions → Arsip Pintar → "Extension options".
 *
 * Tidak ada auto-save — user klik tombol "Simpan" eksplisit. Ini
 * pattern yang lebih aman untuk field sensitif seperti API key.
 *
 * Bagian "Tentang" dibaca dari chrome.runtime.getManifest() supaya
 * selalu sinkron dengan manifest.json tanpa hardcode.
 */

import { loadConfig, saveConfig, clearApiKey } from "../src/storage.js"
import { testConnection } from "../src/api.js"
import { normalizeRules } from "../src/rules.js"

const $ = (sel) => document.querySelector(sel)

const els = {
  inpBaseUrl:    $("#inp-baseurl"),
  inpApiKey:     $("#inp-apikey"),
  btnToggleKey:  $("#btn-toggle-key"),
  inpAutoArchive:$("#inp-autoarchive"),
  inpNotif:      $("#inp-notif"),
  btnSave:       $("#btn-save"),
  btnTestConn:   $("#btn-test-conn"),
  btnReset:      $("#btn-reset"),
  statusBox:     $("#status-box"),
  aboutDl:       $("#about-dl"),
  // ── v1.2 ────────────────────────────────────────────────
  ruleModeAll:      $("#rule-mode-all"),
  ruleModeAllowlist: $("#rule-mode-allowlist"),
  inpAllow:      $("#inp-allow"),
  inpDeny:       $("#inp-deny"),
  inpScanner:    $("#inp-scanner"),
  inpScannerAuto:$("#inp-scanner-auto"),
  inpQueueRetry: $("#inp-queue-retry"),
  inpQueueMax:   $("#inp-queue-max"),
  inpConfidence: $("#inp-confidence"),
}

let apiKeyRevealed = false

document.addEventListener("DOMContentLoaded", async () => {
  await load()
  renderAbout()

  els.btnToggleKey.addEventListener("click", toggleKeyVisibility)
  els.btnSave.addEventListener("click", save)
  els.btnTestConn.addEventListener("click", testConn)
  els.btnReset.addEventListener("click", resetAll)
})

/* ── Isi bagian "Tentang" dari manifest ─────────────────────────────────── */
function renderAbout() {
  const m = chrome.runtime.getManifest()

  // Ukuran file diterima — ambil dari config jika tersedia, fallback ke
  // nilai PRD yang sama dengan config.js (10 MB).
  const maxMb = 10

  // Tipe file — bisa dikembangkan dari ALLOWED_EXTENSIONS di config.js,
  // tapi untuk options page cukup teks ringkas.
  const acceptedTypes = "PDF, gambar (PNG/JPG/JPEG/GIF/WEBP/BMP/TIFF)"

  // Minimum Chrome version dari manifest (kalau ada).
  const minChrome = m.minimum_chrome_version
    ? `Chrome ≥ ${m.minimum_chrome_version}`
    : "—"

  // Permissions — tampilkan sebagai daftar yang mudah dibaca.
  const perms = (m.permissions || []).join(", ")

  const rows = [
    ["Nama",              m.name],
    ["Versi",             m.version],
    ["Deskripsi",         m.description],
    ["Author",            m.author || "—"],
    ["Minimum browser",   minChrome],
    ["Backend default",   m.host_permissions?.[0]?.replace("/*", "") ?? "—"],
    ["Batas ukuran file", `${maxMb} MB (sesuai PRD NFR-01)`],
    ["Tipe file diterima",acceptedTypes],
    ["Permissions",       perms || "—"],
  ]

  els.aboutDl.innerHTML = ""
  for (const [label, value] of rows) {
    const dt = document.createElement("dt")
    dt.textContent = label

    const dd = document.createElement("dd")
    // Wrap URL-like value dalam <code>
    if (value && (value.startsWith("http") || value.startsWith("chrome"))) {
      const code = document.createElement("code")
      code.textContent = value
      dd.appendChild(code)
    } else {
      dd.textContent = value ?? "—"
    }

    els.aboutDl.appendChild(dt)
    els.aboutDl.appendChild(dd)
  }
}

/* ── Load config ke form ─────────────────────────────────────────────────── */
async function load() {
  const cfg = await loadConfig()
  els.inpBaseUrl.value         = cfg.backendBaseUrl
  els.inpApiKey.value          = cfg.apiKey
  els.inpAutoArchive.checked   = cfg.autoArchive
  els.inpNotif.checked         = cfg.showNotifications

  const rules = normalizeRules(cfg.domainRules)
  if (rules.mode === "allowlist") els.ruleModeAllowlist.checked = true
  else els.ruleModeAll.checked = true
  els.inpAllow.value           = rules.allow.join("\n")
  els.inpDeny.value            = rules.deny.join("\n")

  els.inpScanner.checked       = cfg.scannerEnabled
  els.inpScannerAuto.checked   = cfg.scannerAutoOpen
  els.inpQueueRetry.checked    = cfg.queueAutoRetry
  els.inpQueueMax.value        = String(cfg.queueMaxItems)
  els.inpConfidence.value      = String(cfg.minConfidence)
}

function toggleKeyVisibility() {
  apiKeyRevealed = !apiKeyRevealed
  els.inpApiKey.type         = apiKeyRevealed ? "text" : "password"
  els.btnToggleKey.innerHTML = apiKeyRevealed
    ? `<ion-icon name="eye-off-outline" style="vertical-align:middle;margin-right:3px;"></ion-icon>Sembunyikan`
    : `<ion-icon name="eye-outline"     style="vertical-align:middle;margin-right:3px;"></ion-icon>Tampilkan`
}

async function save() {
  const baseUrl = els.inpBaseUrl.value.trim()
  const apiKey  = els.inpApiKey.value.trim()

  if (apiKey && !apiKey.startsWith("Arsip_Pintar_")) {
    showStatus(
      "Peringatan: Kunci API tidak ber-prefix 'Arsip_Pintar_'. Backend kemungkinan akan menolaknya.",
      "neutral",
    )
  } else {
    showStatus("Konfigurasi disimpan.", "ok")
  }

  if (baseUrl) {
    try {
      const u = new URL(baseUrl)
      if (u.protocol !== "https:" && u.protocol !== "http:") {
        showStatus("Backend URL harus http(s).", "err")
        return
      }
    } catch {
      showStatus("Backend URL tidak valid.", "err")
      return
    }
  }

  await saveConfig({
    backendBaseUrl:    baseUrl,
    apiKey,
    autoArchive:       els.inpAutoArchive.checked,
    showNotifications: els.inpNotif.checked,
    domainRules: normalizeRules({
      mode: els.ruleModeAllowlist.checked ? "allowlist" : "all",
      allow: els.inpAllow.value,
      deny: els.inpDeny.value,
    }),
    scannerEnabled:  els.inpScanner.checked,
    scannerAutoOpen: els.inpScannerAuto.checked,
    queueAutoRetry:  els.inpQueueRetry.checked,
    queueMaxItems:   clampInt(els.inpQueueMax.value, 1, 500, 50),
    minConfidence:   clampFloat(els.inpConfidence.value, 0, 1, 0.5),
  })
}

function clampInt(value, min, max, fallback) {
  const n = Number.parseInt(value, 10)
  if (Number.isNaN(n)) return fallback
  return Math.min(max, Math.max(min, n))
}

function clampFloat(value, min, max, fallback) {
  const n = Number.parseFloat(value)
  if (Number.isNaN(n)) return fallback
  return Math.min(max, Math.max(min, n))
}

async function testConn() {
  const original = els.btnTestConn.textContent
  els.btnTestConn.disabled    = true
  els.btnTestConn.textContent = "Menguji…"
  showStatus("Menghubungi server…", "neutral")

  try {
    const me = await testConnection({
      baseUrl: els.inpBaseUrl.value.trim(),
      apiKey:  els.inpApiKey.value.trim(),
    })
    const name  = me?.nama  || me?.email || "tanpa nama"
    const quota = me?.kuota_penyimpanan_byte ?? "—"
    showStatus(
      `Berhasil tersambung. Akun: ${name}. Kuota: ${formatBytes(quota)}.`,
      "ok",
    )
  } catch (err) {
    showStatus(`Gagal: ${err.message}`, "err")
  } finally {
    els.btnTestConn.disabled    = false
    els.btnTestConn.textContent = original
  }
}

async function resetAll() {
  if (
    !confirm(
      "Hapus semua data extension (Kunci API, konfigurasi, statistik, history)?",
    )
  ) return
  await clearApiKey()
  await saveConfig({
    recentUploads: [],
    stats: {
      archivedCount: 0,
      ignoredCount:  0,
      failedCount:   0,
      queuedCount:   0,
      duplicateCount:0,
      lastReset:     Date.now(),
    },
    domainRules: { mode: "all", allow: [], deny: [] },
    scannerEnabled: true,
    scannerAutoOpen: true,
    queueAutoRetry: true,
    queueMaxItems: 50,
    minConfidence: 0.5,
  })
  await load()
  showStatus("Semua data telah dihapus.", "ok")
}

function showStatus(text, kind) {
  els.statusBox.hidden    = false
  els.statusBox.textContent = text
  els.statusBox.className = "ap-status"
  if (kind === "ok")      els.statusBox.classList.add("ap-status--ok")
  else if (kind === "err") els.statusBox.classList.add("ap-status--err")
  else                    els.statusBox.classList.add("ap-status--neutral")
}

function formatBytes(n) {
  if (typeof n !== "number") return "—"
  const mb = n / (1024 * 1024)
  if (mb < 1)    return `${(n / 1024).toFixed(0)} KB`
  if (mb < 1024) return `${mb.toFixed(0)} MB`
  return `${(mb / 1024).toFixed(1)} GB`
}