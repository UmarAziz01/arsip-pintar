/**
 * @api/config
 *
 * Konfigurasi terpusat untuk endpoint backend Arsip Pintar IS.
 *
 * Backend FastAPI di /api:
 *  - Auth:      POST /api/auth/register, /api/auth/login, /api/auth/refresh,
 *               GET  /api/auth/me, POST /api/auth/api-keys (POST/GET/DELETE)
 *  - Dokumen:   /api/dokumen (GET/POST), /api/dokumen/upload (web),
 *               /api/dokumen/extension-upload, /api/dokumen/{id} (GET/PATCH/DELETE),
 *               /api/dokumen/{id}/download-url, /api/dokumen/{id}/raw,
 *               /api/dokumen/search/{by-name,by-metadata,fulltext}
 *  - Master:    /api/labels, /api/tags
 *  - Dashboard: /api/dashboard/categories, /api/dashboard/storage
 *
 * ── DEPLOY TANPA BFF ──────────────────────────────────────────────────
 * Frontend di-host sebagai static site (Vercel/Netlify/Cloudflare Pages).
 * Backend dipanggil langsung dari browser pakai URL absolut — TIDAK
 * melalui proxy/BFF. Yang perlu dijamin:
 *
 *   1. Set VITE_ARSIP_API_URL saat build ke URL publik backend
 *      (mis. "https://api.arsippintar.sinflab.my.id").
 *   2. Backend FastAPI harus whitelist origin frontend di CORS_ORIGINS
 *      (lihat app/core/config.py di backend). allow_credentials=True
 *      dan allow_origins=["*"] TIDAK kompatibel — pakai daftar origin
 *      eksplisit saat FE & BE beda host.
 *   3. Auth pakai Authorization: Bearer header (lihat api/client.ts),
 *      sehingga token TIDAK harus dikirim sebagai cookie ke backend.
 *      Refresh token dikirim via body di POST /auth/refresh — aman
 *      untuk cross-origin.
 *   4. Presigned URL MinIO harus pakai MINIO_PUBLIC_ENDPOINT yang
 *      bisa diakses dari browser (lihat backend .env).
 *
 * env (Vite):
 *  - VITE_ARSIP_API_URL      → origin backend, mis. http://localhost:7000
 *                               WAJIB di-set untuk production build.
 *  - VITE_ARSIP_API_PREFIX   → base path, default "/api"
 */

const envUrl = import.meta.env.VITE_ARSIP_API_URL?.trim()
const envPrefix = import.meta.env.VITE_ARSIP_API_PREFIX?.trim()

const DEFAULT_PREFIX = envPrefix && envPrefix.length > 0 ? envPrefix : "/api"

// Saat dev, origin kosong → pakai path relatif `/api` agar request
// di-proxy Vite ke localhost:7000 (lihat vite.config.ts). Saat prod,
// env WAJIB di-set ke domain publik — kita log error kalau lupa.
let DEFAULT_ORIGIN: string
if (envUrl && envUrl.length > 0) {
  DEFAULT_ORIGIN = envUrl.replace(/\/+$/, "")
} else if (import.meta.env.PROD) {
  DEFAULT_ORIGIN = ""
  // eslint-disable-next-line no-console
  console.error(
    "[arsip-pintar] VITE_ARSIP_API_URL belum di-set. " +
      "Build production akan gagal request ke backend. " +
      "Set env variable saat build, mis. " +
      'VITE_ARSIP_API_URL="https://arsippintar.sinflab.my.id"',
  )
} else {
  // Dev: kosongkan origin → axios pakai baseURL relatif, di-proxy Vite.
  DEFAULT_ORIGIN = ""
}

export const BACKEND_CONFIG = {
  MAIN_API: {
    origin: DEFAULT_ORIGIN,
    prefix: DEFAULT_PREFIX,
    timeout: 30_000,
  },
  paths: {
    auth: {
      me: "/auth/me",
      register: "/auth/register",
      login: "/auth/login",
      refresh: "/auth/refresh",
      apiKeys: "/auth/api-keys",
      apiKeyItem: (id: number | string) => `/auth/api-keys/${id}`,
      changePassword: "/auth/change-password",
      // SSO (OIDC Authorization Code + PKCE).
      // `ssoStart` dipakai sebagai top-level navigation (window.location),
      // bukan XHR, supaya cookie state bisa dibuat tanpa masalah CORS.
      ssoStatus: "/auth/sso/status",
      ssoStart: "/auth/sso/start",
      ssoCallback: "/auth/sso/callback",
      ssoExchange: "/auth/sso/exchange",
    },
    // Google Drive (OAuth2 per-user). `googleConnect` dipakai sebagai
    // top-level navigation (window.location) ke halaman consent Google.
    google: {
      status: "/auth/google/status",
      authorize: "/auth/google/authorize",
      connectTicket: "/auth/google/connect-ticket",
      connect: "/auth/google/connect",
      disconnect: "/auth/google/disconnect",
      sync: "/auth/google/sync",
    },
    labels: "/labels",
    tags: "/tags",
    dokumen: {
      list: "/dokumen",
      upload: "/dokumen/upload",
      extensionUpload: "/dokumen/extension-upload",
      item: (id: string) => `/dokumen/${id}`,
      // Antrian dokumen PERLU_TINJAUAN — di halaman Upload.
      perluTinjauan: "/dokumen/perlu-tinjauan",
      // PATCH konfirmasi label final dari antrian PERLU_TINJAUAN.
      konfirmasiLabel: (id: string) => `/dokumen/${id}/konfirmasi-label`,
      downloadUrl: (id: string) => `/dokumen/${id}/download-url`,
      raw: (id: string) => `/dokumen/${id}/raw`,
      searchByName: "/dokumen/search/by-name",
      searchByMetadata: "/dokumen/search/by-metadata",
      searchFulltext: "/dokumen/search/fulltext",
    },
    dashboard: {
      categories: "/dashboard/categories",
      storage: "/dashboard/storage",
    },
    admin: {
      // Storage monitor
      storageOverview: "/admin/storage/overview",
      storageUsers: "/admin/storage/users",
      storageStatusDistribution: "/admin/storage/status-distribution",
      // User management
      users: "/admin/users",
      userDetail: (id: string) => `/admin/users/${id}`,
      userQuota: (id: string) => `/admin/users/${id}/quota`,
      userResetUsage: (id: string) => `/admin/users/${id}/reset-usage`,
      userResetPassword: (id: string) => `/admin/users/${id}/reset-password`,
      userActive: (id: string) => `/admin/users/${id}/active`,
      userApiKeys: (id: string) => `/admin/users/${id}/api-keys`,
      // API key admin
      apiKeys: "/admin/api-keys",
      apiKeysBulk: "/admin/api-keys/bulk",
      apiKeyItem: (id: number | string) => `/admin/api-keys/${id}`,
      // Model files
      modelsStatus: "/admin/models/status",
      modelsUpload: "/admin/models/onnx",
      // Konfigurasi SSO (env baseline + override file JSON)
      ssoConfig: "/admin/sso/config",
      // Konfigurasi Google Drive (env baseline + override file JSON)
      gdriveConfig: "/admin/gdrive/config",
    },
  },
} as const

export type BackendConfig = typeof BACKEND_CONFIG

/** Gabung origin + prefix jadi baseURL axios. */
export const API_BASE_URL = DEFAULT_ORIGIN
  ? `${BACKEND_CONFIG.MAIN_API.origin}${BACKEND_CONFIG.MAIN_API.prefix}`
  : BACKEND_CONFIG.MAIN_API.prefix

/** True kalau baseURL menunjuk ke origin yang berbeda dari host FE. */
export const IS_CROSS_ORIGIN =
  typeof window !== "undefined" &&
  DEFAULT_ORIGIN.length > 0 &&
  (() => {
    try {
      return new URL(API_BASE_URL).origin !== window.location.origin
    } catch {
      return false
    }
  })()
