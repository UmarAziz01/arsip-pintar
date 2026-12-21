/**
 * Pemindai halaman portal (content script).
 *
 * Banyak portal akademik tidak "mendownload" dokumen sebagai file —
 * dokumen dibuka di halaman print/cetak, atau di dalam <iframe>. Events
 * ``chrome.downloads`` tidak menangkap kasus itu sama sekali.
 *
 * Content script ini memindai DOM untuk mencari kandidat dokumen:
 *   - link ke file .pdf
 *   - <iframe>/<embed> yang memuat .pdf
 *   - link dengan atribut download
 *   - link ke file gambar (png/jpg/webp/bmp/tiff) —Certificates & screenshot
 *     KRS sering berupa gambar, bukan PDF
 *   - elemen <img> berukuran dokumen (bukan icon/thumbnail kecil)
 *   - link yang URL-nya mengandung kata kunci cetak/print/unduh
 *
 * Dua cara interaksi (ala Google Drive "Save to Drive"):
 *   1. HOVER — saat kursor di atas link/gambar kandidat, muncul tombol
 *      kecil "Simpan ke Arsip Pintar" tepat di samping elemen itu.
 *   2. PANEL — daftar semua kandidat di halaman, untuk dipilih sekaligus.
 *
 * Hasilnya dikirim ke background, yang mengunduh file lalu mengirim ke
 * Arsip Pintar untuk diklasifikasi (OCR + IndoBERT) seperti biasa.
 *
 * Tidak butuh permission baru: host_permissions sudah mencakup
 * http/https semua situs, dan content script hanya membaca DOM yang
 * sudah terbuka di tab user.
 */

// everything below dibungkus IIFE supaya aman kalau script di-inject
// ulang (mis. lewat chrome.scripting.executeScript) — deklarasi const
// di scope global akan error bila di-declare dua kali.
;(function () {
const AP_ID = "ap-scanner"

const KEYWORD_HINTS = [
  "cetak",
  "print",
  "download",
  "unduh",
  "dokumen",
  "berkas",
  "transkrip",
  "khs",
  "krs",
  "sertifikat",
  "skripsi",
  "sidang",
  "nilai",
]

const PDF_EXT = /\.pdf($|[?#])/i

// Ekstensi file yang bisa diarsipkan. Disesuaikan dengan yang didukung
// backend (lihat backend/app/core/archive_engine.py): PDF + gambar raster.
// GIF sengaja tidak dipakai — server belum menerima format itu.
const FILE_EXT = /\.(pdf|png|jpe?g|webp|bmp|tiff?)($|[?#])/i

// Elemen <img> yang terlalu kecil kemungkinan besar icon/avatar, bukan
// dokumen. Ambang ini mencegah panel penuh gambar UI.
const MIN_IMG_SIZE = 120

function initScanner() {
  let cfg = {
    scannerEnabled: true,
    scannerAutoOpen: true,
    backendBaseUrl: "",
  }

  let candidates = []
  let panelOpen = false
  let host = null
  let shadow = null
  let hoverHost = null

  loadSettings()
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local") return
    if (changes["ap.scannerEnabled"] || changes["ap.backendBaseUrl"]) {
      loadSettings().then(() => {
        if (!cfg.scannerEnabled) removePanel()
        else scheduleScan()
      })
    }
  })

  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg || typeof msg !== "object") return
    if (msg.type === "AP_SCANNER_TOGGLE") {
      ensurePanel()
      scan()
      togglePanel(!panelOpen)
    } else if (msg.type === "AP_SCANNER_SCAN") {
      ensurePanel()
      scan()
    }
  })

  async function loadSettings() {
    try {
      const stored = await chrome.storage.local.get([
        "ap.scannerEnabled",
        "ap.scannerAutoOpen",
        "ap.backendBaseUrl",
      ])
      cfg.scannerEnabled = stored["ap.scannerEnabled"] ?? true
      cfg.scannerAutoOpen = stored["ap.scannerAutoOpen"] ?? true
      cfg.backendBaseUrl = stored["ap.backendBaseUrl"] || ""
    } catch (_) {
      /* default saja */
    }
  }

  function isOwnApp() {
    if (!cfg.backendBaseUrl) return false
    try {
      return new URL(location.href).origin === new URL(cfg.backendBaseUrl).origin
    } catch (_) {
      return false
    }
  }

  let scanTimer = null
  function scheduleScan() {
    clearTimeout(scanTimer)
    scanTimer = setTimeout(scan, 600)
  }

  function scan() {
    if (!cfg.scannerEnabled) return
    if (isOwnApp()) {
      removePanel()
      return
    }
    const found = collectCandidates()
    const changed =
      found.length !== candidates.length ||
      found.some((c, i) => !candidates[i] || c.url !== candidates[i].url)
    candidates = found
    if (!candidates.length) {
      removePanel()
      return
    }
    ensurePanel()
    renderPanel()
    if (changed && cfg.scannerAutoOpen) openPanel()
  }

  /**
   * Kumpulkan kandidat dokumen dari DOM.
   */
  function collectCandidates() {
    const out = []
    const seen = new Set()

    const push = (url, label, confidence, kind) => {
      if (!url) return
      if (url.startsWith("#")) return
      if (/^(javascript|data|blob):/i.test(url)) return
      let abs
      try {
        abs = new URL(url, location.href).href
      } catch (_) {
        return
      }
      if (seen.has(abs)) return
      seen.add(abs)
      out.push({ url: abs, label: label || "", confidence, kind })
    }

    // 1. Link ke file dokumen (PDF) atau gambar besar.
    document.querySelectorAll("a[href]").forEach((a) => {
      const href = a.getAttribute("href") || ""
      const text = (a.textContent || a.title || "").trim().slice(0, 120)
      if (PDF_EXT.test(href)) {
        push(href, text, 1, "pdf")
      } else if (FILE_EXT.test(href)) {
        // Link ke gambar / file lain yang didukung server.
        push(href, text, 0.9, "file")
      } else if (a.hasAttribute("download")) {
        push(href, text, 0.85, "download")
      } else {
        const low = href.toLowerCase()
        if (KEYWORD_HINTS.some((k) => low.includes(k))) {
          push(href, text, 0.6, "hint")
        }
      }
    })

    // 2. Gambar yang ditampilkan langsung (sertifikat/KRS berupa gambar).
    document.querySelectorAll("img[src]").forEach((img) => {
      const src = img.getAttribute("src") || ""
      if (!FILE_EXT.test(src)) return
      if (isDecorativeImage(img, src)) return
      const alt = (img.getAttribute("alt") || img.getAttribute("title") || "").trim()
      push(src, alt || "Gambar dokumen", 0.75, "image")
    })

    // 3. Embed PDF (iframe/object/embed).
    document
      .querySelectorAll("iframe[src], object[data], embed[src]")
      .forEach((el) => {
        const src = el.getAttribute("src") || el.getAttribute("data") || ""
        if (PDF_EXT.test(src)) {
          push(src, el.getAttribute("title") || "Dokumen dalam frame", 0.9, "embed")
        }
      })

    // 4. Tombol/anchor dengan handler cetak yang menyimpan PDF.
    document
      .querySelectorAll("[data-download-url], [data-url-dokumen], [data-file]")
      .forEach((el) => {
        const url =
          el.getAttribute("data-download-url") ||
          el.getAttribute("data-url-dokumen") ||
          el.getAttribute("data-file")
        push(url, (el.textContent || "").trim().slice(0, 120), 0.7, "data-attr")
      })

    // Urutkan: keyakinan tertinggi dulu.
    out.sort((a, b) => b.confidence - a.confidence)
    return out.slice(0, 80)
  }

  /**
   * Abaikan gambar kecil/decorative (icon, avatar, logo, spacer).
   */
  function isDecorativeImage(img, src) {
    const low = src.toLowerCase()
    if (/(icon|logo|avatar|spacer|blank|placeholder|pixel|emoji|favicon)/.test(low)) {
      return true
    }
    const w = img.naturalWidth || img.width || 0
    const h = img.naturalHeight || img.height || 0
    if (w && h && (w < MIN_IMG_SIZE || h < MIN_IMG_SIZE)) return true
    if (!w && !h) return false
    return false
  }

  // ── Hover overlay (ala "Save to Drive") ───────────────────────────────
  /**
   * Cari elemen kandidat yang sedang di-hover: link (<a href>) atau gambar
   * (<img src>) yang menunjuk file yang bisa diarsipkan.
   */
  function findHoverCandidate(el) {
    let node = el
    let depth = 0
    while (node && node !== document.body && depth < 5) {
      if (node.tagName === "A" && node.hasAttribute("href")) {
        const href = node.getAttribute("href") || ""
        if (FILE_EXT.test(href)) {
          return {
            url: absolute(href),
            label:
              (node.textContent || node.title || "").trim().slice(0, 120) ||
              "Dokumen",
            kind: PDF_EXT.test(href) ? "pdf" : "file",
          }
        }
      }
      if (node.tagName === "IMG" && node.hasAttribute("src")) {
        const src = node.getAttribute("src") || ""
        if (FILE_EXT.test(src) && !isDecorativeImage(node, src)) {
          return {
            url: absolute(src),
            label:
              (node.getAttribute("alt") || node.getAttribute("title") || "").trim() ||
              "Gambar dokumen",
            kind: "image",
          }
        }
      }
      node = node.parentElement
      depth++
    }
    return null
  }

  function absolute(url) {
    try {
      return new URL(url, location.href).href
    } catch (_) {
      return ""
    }
  }

  function ensureHoverButton() {
    if (hoverHost && document.body.contains(hoverHost)) return
    hoverHost = document.createElement("div")
    hoverHost.id = `${AP_ID}-hover`
    hoverHost.style.cssText =
      "position:absolute;z-index:2147483647;pointer-events:auto;"
    const sh = hoverHost.attachShadow({ mode: "open" })
    sh.innerHTML = HOVER_TEMPLATE
    sh.getElementById("ap-hover-btn").addEventListener("click", (e) => {
      e.preventDefault()
      e.stopPropagation()
      const url = hoverHost.dataset.url
      if (url) sendCapture(url, hoverHost.dataset.label || "")
      hideHoverButton()
    })
    ;(document.body || document.documentElement).appendChild(hoverHost)
  }

  function showHoverButton(candidate, rect) {
    ensureHoverButton()
    const top = Math.max(4, rect.top + window.scrollY - 30)
    const left = Math.min(
      Math.max(4, rect.right + window.scrollX + 6),
      window.scrollX + document.documentElement.clientWidth - 190,
    )
    hoverHost.dataset.url = candidate.url
    hoverHost.dataset.label = candidate.label
    hoverHost.style.top = `${top}px`
    hoverHost.style.left = `${left}px`
    hoverHost.style.display = "block"
  }

  function hideHoverButton() {
    if (hoverHost) hoverHost.style.display = "none"
  }

  let hoverHideTimer = null

  document.addEventListener(
    "mouseover",
    (ev) => {
      if (!cfg.scannerEnabled) return
      const target = ev.target
      if (!(target instanceof Element)) return
      if (hoverHost && hoverHost.contains(target)) return
      clearTimeout(hoverHideTimer)
      const candidate = findHoverCandidate(target)
      if (!candidate) {
        hoverHideTimer = setTimeout(hideHoverButton, 120)
        return
      }
      const rect = target.getBoundingClientRect()
      showHoverButton(candidate, rect)
    },
    true,
  )

  // Jangan sembunyikan tombol saat kursor berpindah ke tombol itu
  // sendiri (relatedTarget di-retarget ke host shadow DOM).
  document.addEventListener(
    "mouseout",
    (ev) => {
      const related = ev.relatedTarget
      if (related && hoverHost && (hoverHost === related || hoverHost.contains(related))) {
        return
      }
      clearTimeout(hoverHideTimer)
      hoverHideTimer = setTimeout(hideHoverButton, 120)
    },
    true,
  )
  window.addEventListener("scroll", () => hideHoverButton(), true)
  window.addEventListener("blur", () => hideHoverButton())

  // ── Panel ────────────────────────────────────────────────────────────
  function ensurePanel() {
    if (host && document.body.contains(host)) return
    host = document.createElement("div")
    host.id = AP_ID
    host.style.cssText =
      "position:fixed;right:16px;bottom:16px;z-index:2147483647;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;"
    shadow = host.attachShadow({ mode: "open" })
    shadow.innerHTML = TEMPLATE
    ;(document.body || document.documentElement).appendChild(host)

    shadow.getElementById("ap-fab").addEventListener("click", () => {
      togglePanel(!panelOpen)
    })
    shadow.getElementById("ap-close").addEventListener("click", () => {
      togglePanel(false)
    })
    shadow.getElementById("ap-all").addEventListener("click", () => {
      captureAll()
    })
  }

  function removePanel() {
    if (host && host.parentNode) host.parentNode.removeChild(host)
    host = null
    shadow = null
    panelOpen = false
    candidates = []
    hideHoverButton()
  }

  function openPanel() {
    if (!shadow) return
    panelOpen = true
    shadow.getElementById("ap-panel").style.display = "block"
    shadow.getElementById("ap-fab").style.display = "none"
    renderPanel()
  }

  function togglePanel(open) {
    if (!shadow) return
    panelOpen = open
    shadow.getElementById("ap-panel").style.display = open ? "block" : "none"
    shadow.getElementById("ap-fab").style.display = open ? "none" : "flex"
    if (open) renderPanel()
  }

  function renderPanel() {
    if (!shadow) return
    const list = shadow.getElementById("ap-list")
    shadow.getElementById("ap-count").textContent =
      `${candidates.length} dokumen ditemukan`
    list.innerHTML = ""
    for (const c of candidates) {
      const li = document.createElement("li")
      li.className = "ap-item"

      const name = document.createElement("div")
      name.className = "ap-item-name"
      name.textContent = c.label || shortUrl(c.url)
      name.title = c.url

      const meta = document.createElement("div")
      meta.className = "ap-item-meta"
      const badge = document.createElement("span")
      badge.className = "ap-badge"
      badge.textContent = kindLabel(c.kind)
      meta.appendChild(badge)
      const conf = document.createElement("span")
      conf.textContent = `keyakinan ${Math.round(c.confidence * 100)}%`
      meta.appendChild(conf)

      const btn = document.createElement("button")
      btn.className = "ap-btn"
      btn.textContent = "Arsipkan"
      btn.addEventListener("click", () => capture(c, btn))

      li.appendChild(name)
      li.appendChild(meta)
      li.appendChild(btn)
      list.appendChild(li)
    }
  }

  function kindLabel(kind) {
    if (kind === "pdf") return "PDF"
    if (kind === "file") return "File"
    if (kind === "image") return "Gambar"
    if (kind === "download") return "Unduhan"
    if (kind === "embed") return "Frame"
    return "Kandidat"
  }

  function capture(candidate, btn) {
    if (btn) {
      btn.disabled = true
      btn.textContent = "Dikirim…"
    }
    sendCapture(candidate.url, candidate.label, (ok) => {
      if (!btn) return
      btn.disabled = false
      btn.textContent = ok ? "Terkirim ✓" : "Gagal"
      btn.classList.add(ok ? "ap-ok" : "ap-err")
    })
  }

  function sendCapture(url, label, cb) {
    try {
      chrome.runtime.sendMessage(
        { type: "AP_SCANNER_CAPTURE", url, label },
        (resp) => {
          if (chrome.runtime.lastError) {
            cb?.(false)
            return
          }
          cb?.(resp?.ok === true)
        },
      )
    } catch (_) {
      cb?.(false)
    }
  }

  function captureAll() {
    for (const c of candidates) {
      sendCapture(c.url, c.label)
    }
    const badge = shadow?.getElementById("ap-count")
    if (badge) badge.textContent = `${candidates.length} dokumen dikirim`
  }

  function shortUrl(url) {
    try {
      const u = new URL(url)
      const name = u.pathname.split("/").filter(Boolean).pop()
      return name || u.host
    } catch (_) {
      return url
    }
  }

  // Scan awal + scan ulang saat halaman berubah (SPA).
  scheduleScan()
  if (typeof MutationObserver !== "undefined") {
    try {
      const mo = new MutationObserver(() => scheduleScan())
      mo.observe(document.documentElement, { childList: true, subtree: true })
    } catch (_) {}
  }
}

const HOVER_TEMPLATE = `
<style>
  :host { all: initial; }
  button {
    display: inline-flex; align-items: center; gap: 5px;
    background: #18181b; color: #fafafa; border: none; border-radius: 999px;
    padding: 5px 11px; font-size: 11.5px; font-weight: 600; cursor: pointer;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    box-shadow: 0 4px 14px rgba(15, 23, 42, .28);
    white-space: nowrap;
  }
  button:hover { opacity: .9; }
</style>
<button id="ap-hover-btn" type="button">⤓ Simpan ke Arsip Pintar</button>
`

const TEMPLATE = `
<style>
  :host { all: initial; }
  .ap-panel {
    width: 320px;
    max-height: 420px;
    display: flex;
    flex-direction: column;
    background: #ffffff;
    color: #111827;
    border: 1px solid #e2e4e9;
    border-radius: 10px;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.18);
    overflow: hidden;
    font-size: 13px;
    line-height: 1.45;
  }
  .ap-head {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 10px 12px;
    background: #f3f4f6;
    border-bottom: 1px solid #e2e4e9;
  }
  .ap-head strong { font-size: 13px; font-weight: 700; flex: 1; }
  .ap-x {
    background: transparent; border: none; cursor: pointer;
    font-size: 16px; line-height: 1; color: #6b7280; padding: 2px 4px;
  }
  .ap-x:hover { color: #111827; }
  .ap-sub { font-size: 11px; color: #4b5563; font-weight: 500; }
  .ap-list { list-style: none; margin: 0; padding: 0; overflow-y: auto; max-height: 320px; }
  .ap-item { padding: 8px 12px; border-bottom: 1px solid #f0f1f4; }
  .ap-item:last-child { border-bottom: none; }
  .ap-item-name {
    font-weight: 600; font-size: 12px; color: #111827;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .ap-item-meta {
    display: flex; gap: 6px; align-items: center;
    font-size: 10.5px; color: #4b5563; margin: 2px 0 6px;
  }
  .ap-badge {
    background: #eef0f3; color: #374151; border-radius: 4px;
    padding: 1px 5px; font-weight: 700; font-size: 9.5px;
  }
  .ap-btn {
    background: #18181b; color: #fafafa; border: none; border-radius: 6px;
    padding: 4px 10px; font-size: 11px; font-weight: 600; cursor: pointer;
  }
  .ap-btn:hover { opacity: .88; }
  .ap-btn.ap-ok { background: #15803d; }
  .ap-btn.ap-err { background: #b91c1c; }
  .ap-foot { padding: 8px 12px; border-top: 1px solid #e2e4e9; background: #fafafa; }
  .ap-foot .ap-btn { width: 100%; }
  .ap-fab {
    display: flex; align-items: center; gap: 6px;
    background: #18181b; color: #fafafa; border: none; border-radius: 999px;
    padding: 8px 14px; font-size: 12px; font-weight: 600; cursor: pointer;
    box-shadow: 0 6px 20px rgba(15, 23, 42, .25);
  }
  .ap-fab:hover { opacity: .9; }
</style>
<button class="ap-fab" id="ap-fab" style="display:none">📄 <span id="ap-fab-count">0</span></button>
<div class="ap-panel" id="ap-panel" style="display:none">
  <div class="ap-head">
    <div style="flex:1">
      <strong>Arsip Pintar</strong>
      <div class="ap-sub" id="ap-count">memindai…</div>
    </div>
    <button class="ap-x" id="ap-close" aria-label="Tutup">×</button>
  </div>
  <ul class="ap-list" id="ap-list"></ul>
  <div class="ap-foot">
    <button class="ap-btn" id="ap-all">Arsipkan semua</button>
  </div>
</div>
`

// Boot — dijalankan paling akhir supaya semua const di atas sudah siap.
// Guard ini mencegah inisialisasi ganda saat script di-inject ulang.
if (!window.__AP_SCANNER__) {
  window.__AP_SCANNER__ = true
  initScanner()
}
})()
