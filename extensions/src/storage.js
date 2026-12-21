/**
 * Wrapper chrome.storage.local dengan API promise-based + default values.
 *
 * Kenapa tidak pakai chrome.storage.sync: API key adalah kredensial
 * sensitif. Sync ke Google account = risiko keamanan. Local-only.
 */

import {
  STORAGE_KEYS,
  DEFAULT_BACKEND_BASE_URL,
  DEFAULT_DOMAIN_RULES,
  DEFAULT_MIN_CONFIDENCE,
  DEFAULT_QUEUE_MAX_ITEMS,
  MAX_RECENT_HASHES,
} from "./config.js"

/**
 * Ambil semua config sekaligus. Return object dengan default value
 * kalau key belum ada. Dipakai background & popup saat boot.
 */
export async function loadConfig() {
  const stored = await chrome.storage.local.get([
    STORAGE_KEYS.apiKey,
    STORAGE_KEYS.backendBaseUrl,
    STORAGE_KEYS.autoArchive,
    STORAGE_KEYS.showNotifications,
    STORAGE_KEYS.recentUploads,
    STORAGE_KEYS.stats,
    STORAGE_KEYS.domainRules,
    STORAGE_KEYS.minConfidence,
    STORAGE_KEYS.scannerEnabled,
    STORAGE_KEYS.scannerAutoOpen,
    STORAGE_KEYS.queueAutoRetry,
    STORAGE_KEYS.queueMaxItems,
  ])

  const rules = stored[STORAGE_KEYS.domainRules] || DEFAULT_DOMAIN_RULES

  return {
    apiKey: stored[STORAGE_KEYS.apiKey] ?? "",
    backendBaseUrl: stored[STORAGE_KEYS.backendBaseUrl] ?? DEFAULT_BACKEND_BASE_URL,
    autoArchive: stored[STORAGE_KEYS.autoArchive] ?? true,
    showNotifications: stored[STORAGE_KEYS.showNotifications] ?? true,
    recentUploads: stored[STORAGE_KEYS.recentUploads] ?? [],
    stats: stored[STORAGE_KEYS.stats] ?? {
      archivedCount: 0,
      ignoredCount: 0,
      failedCount: 0,
      lastReset: Date.now(),
    },
    domainRules: {
      mode: rules.mode === "allowlist" ? "allowlist" : "all",
      allow: Array.isArray(rules.allow) ? rules.allow : [],
      deny: Array.isArray(rules.deny) ? rules.deny : [],
    },
    minConfidence:
      typeof stored[STORAGE_KEYS.minConfidence] === "number"
        ? stored[STORAGE_KEYS.minConfidence]
        : DEFAULT_MIN_CONFIDENCE,
    scannerEnabled: stored[STORAGE_KEYS.scannerEnabled] ?? true,
    scannerAutoOpen: stored[STORAGE_KEYS.scannerAutoOpen] ?? true,
    queueAutoRetry: stored[STORAGE_KEYS.queueAutoRetry] ?? true,
    queueMaxItems:
      typeof stored[STORAGE_KEYS.queueMaxItems] === "number"
        ? stored[STORAGE_KEYS.queueMaxItems]
        : DEFAULT_QUEUE_MAX_ITEMS,
  }
}

/**
 * Simpan sebagian config (partial update). Hanya field yang dikirim
 * yang akan di-write — sisanya tidak disentuh.
 */
export async function saveConfig(partial) {
  const updates = {}
  if ("apiKey" in partial) updates[STORAGE_KEYS.apiKey] = partial.apiKey
  if ("backendBaseUrl" in partial) updates[STORAGE_KEYS.backendBaseUrl] = partial.backendBaseUrl
  if ("autoArchive" in partial) updates[STORAGE_KEYS.autoArchive] = partial.autoArchive
  if ("showNotifications" in partial) updates[STORAGE_KEYS.showNotifications] = partial.showNotifications
  if ("recentUploads" in partial) updates[STORAGE_KEYS.recentUploads] = partial.recentUploads
  if ("stats" in partial) updates[STORAGE_KEYS.stats] = partial.stats
  if ("domainRules" in partial) updates[STORAGE_KEYS.domainRules] = partial.domainRules
  if ("minConfidence" in partial) updates[STORAGE_KEYS.minConfidence] = partial.minConfidence
  if ("scannerEnabled" in partial) updates[STORAGE_KEYS.scannerEnabled] = partial.scannerEnabled
  if ("scannerAutoOpen" in partial) updates[STORAGE_KEYS.scannerAutoOpen] = partial.scannerAutoOpen
  if ("queueAutoRetry" in partial) updates[STORAGE_KEYS.queueAutoRetry] = partial.queueAutoRetry
  if ("queueMaxItems" in partial) updates[STORAGE_KEYS.queueMaxItems] = partial.queueMaxItems
  await chrome.storage.local.set(updates)
}

export async function clearApiKey() {
  await chrome.storage.local.remove(STORAGE_KEYS.apiKey)
}

/**
 * Tambah satu entry ke recent uploads (untuk UI popup).
 * Auto-trim ke MAX_RECENT_UPLOADS, auto-bump stats counter.
 */
export async function recordUpload(entry, stats) {
  const cfg = await loadConfig()
  const recent = [entry, ...cfg.recentUploads].slice(0, 30)

  const newStats = { ...cfg.stats }
  if (stats === "archived") newStats.archivedCount += 1
  else if (stats === "ignored") newStats.ignoredCount += 1
  else if (stats === "failed") newStats.failedCount += 1
  else if (stats === "queued") newStats.queuedCount = (newStats.queuedCount || 0) + 1
  else if (stats === "duplicate") newStats.duplicateCount = (newStats.duplicateCount || 0) + 1

  await saveConfig({ recentUploads: recent, stats: newStats })
}

export async function resetStats() {
  await saveConfig({
    stats: {
      archivedCount: 0,
      ignoredCount: 0,
      failedCount: 0,
      queuedCount: 0,
      duplicateCount: 0,
      lastReset: Date.now(),
    },
  })
}

/**
 * Listener perubahan storage — dipakai popup untuk auto-refresh
 * ketika background update recent uploads.
 */
export function onConfigChanged(handler) {
  const listener = (changes, areaName) => {
    if (areaName !== "local") return
    handler(changes)
  }
  chrome.storage.onChanged.addListener(listener)
  return () => chrome.storage.onChanged.removeListener(listener)
}

/* ── Deteksi duplikat (fingerprint file) ────────────────────────────────── */

/**
 * Sudah pernah lihat file dengan hash ini?
 *
 * Disimpan di chrome.storage.local (bukan IndexedDB) supaya pengecekan
 * cepat dan bisa dilakukan sebelum enqueue ke antrean.
 */
export async function isHashSeen(hash) {
  if (!hash) return false
  try {
    const stored = await chrome.storage.local.get([STORAGE_KEYS.recentHashes])
    const list = stored[STORAGE_KEYS.recentHashes] || []
    return list.some((e) => e && e.hash === hash)
  } catch (_) {
    return false
  }
}

/**
 * Tandai hash sebagai "sudah pernah diarsipkan" supaya file identik
 * berikutnya tidak di-upload dua kali.
 */
export async function markHashSeen(hash) {
  if (!hash) return
  try {
    const stored = await chrome.storage.local.get([STORAGE_KEYS.recentHashes])
    const list = (stored[STORAGE_KEYS.recentHashes] || []).filter(
      (e) => e && e.hash !== hash,
    )
    list.unshift({ hash, ts: Date.now() })
    await chrome.storage.local.set({
      [STORAGE_KEYS.recentHashes]: list.slice(0, MAX_RECENT_HASHES),
    })
  } catch (_) {
    /* hash tracker bersifat best-effort */
  }
}
