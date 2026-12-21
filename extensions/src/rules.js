/**
 * Aturan domain — menentukan apakah dokumen dari suatu situs boleh
 * otomatis diarsipkan.
 *
 * Motifasi: tanpa aturan ini, setiap PDF yang diunduh dari mana pun
 * langsung dikirim ke server. Portal akademik biasanya punya domain
 * sendiri (mis. portal.sinf-uinsa.ac.id) — hanya domain itu yang perlu
 * diawasi, sedangkan sisanya (browser, social media, random blog) sebaiknya
 * diabaikan.
 *
 * Format aturan:
 *   - ``mode: "all"``      → semua domain boleh (default).
 *   - ``mode: "allowlist"``→ hanya domain di ``allow`` yang boleh.
 *   - ``deny``            → selalu menang atas ``allow`` (blacklist).
 *
 * Pola domain yang didukung:
 *   ``portal.sinf-uinsa.ac.id``  → host persis sama
 *   ``*.sinflab.my.id``          → host persis ATAU subdomain
 *   ``*``                       → semua host
 */

/** Aturan bawaan — semua domain boleh, tidak ada yang diblokir. */
export const DEFAULT_DOMAIN_RULES = {
  mode: "all",
  allow: [],
  deny: [],
}

/**
 * Ambil host (tanpa port, lowercase) dari sebuah URL.
 * Return "" kalau URL tidak valid.
 */
export function hostOf(url) {
  try {
    return new URL(url).host.toLowerCase()
  } catch (_) {
    return ""
  }
}

/**
 * Normalisasi pola domain: buang skema, path, trailing slash, dan
 * lowercase. "https://*.SINF.id/path" → "*.sinf.id".
 */
export function normalizePattern(raw) {
  let p = String(raw || "").trim().toLowerCase()
  if (!p) return ""
  p = p.replace(/^[a-z0-9+.-]+:\/\//, "")
  p = p.split("/")[0]
  p = p.replace(/:\d+$/, "")
  return p
}

/**
 * Cocokkan host dengan satu pola aturan.
 */
export function hostMatches(host, pattern) {
  const h = normalizePattern(host)
  const p = normalizePattern(pattern)
  if (!h || !p) return false
  if (p === "*") return true
  if (p.startsWith("*.")) {
    const base = p.slice(2)
    return h === base || h.endsWith("." + base)
  }
  return h === p
}

/**
 * Normalisasi daftar aturan dari config mentah (bisa null/kasal).
 */
export function normalizeRules(raw) {
  const src = raw && typeof raw === "object" ? raw : {}
  const asList = (v) =>
    Array.isArray(v)
      ? v.map(normalizePattern).filter(Boolean)
      : String(v || "")
          .split(/[\n,]/)
          .map(normalizePattern)
          .filter(Boolean)
  return {
    mode: src.mode === "allowlist" ? "allowlist" : "all",
    allow: asList(src.allow),
    deny: asList(src.deny),
  }
}

/**
 * Putuskan apa yang harus dilakukan untuk sebuah URL.
 *
 * Return: { action: "allow" | "deny" | "default", reason: string }
 *   - "allow"   → domain secara eksplisit diizinkan
 *   - "deny"    → domain diblokir (tidak boleh diarsipkan otomatis)
 *   - "default" → tidak ada aturan yang cocok, pakai perilaku bawaan
 */
export function evaluateDomain(url, rules) {
  const r = normalizeRules(rules)
  const host = hostOf(url)
  if (!host) return { action: "default", reason: "" }

  for (const pat of r.deny) {
    if (hostMatches(host, pat)) {
      return { action: "deny", reason: `Domain ${host} ada di daftar blokir` }
    }
  }
  for (const pat of r.allow) {
    if (hostMatches(host, pat)) {
      return { action: "allow", reason: `Domain ${host} ada di daftar putih` }
    }
  }
  if (r.mode === "allowlist" && r.allow.length > 0) {
    return {
      action: "deny",
      reason: `Domain ${host} tidak ada di daftar putih`,
    }
  }
  return { action: "default", reason: "" }
}
