/**
 * @lib/sso
 *
 * Helper untuk alur login SSO (OIDC Authorization Code + PKCE).
 *
 * Alur di browser:
 *   1. User klik tombol SSO → top-level navigation ke backend
 *      ``/api/auth/sso/start`` (bukan XHR, supaya cookie state aman).
 *   2. Backend redirect ke provider SSO.
 *   3. Provider redirect balik ke callback backend, backend redirect ke
 *      ``{originFE}/sso/callback?code=...``.
 *   4. FE tukar kode itu jadi token JWT via POST /api/auth/sso/exchange.
 */

import { API_BASE_URL, BACKEND_CONFIG } from "@/api/config"

/** Path halaman callback di frontend (harus sama dengan FE_SSO_CALLBACK_PATH di backend). */
export const FE_SSO_CALLBACK_PATH = "/sso/callback"

/**
 * URL absolut untuk memulai alur SSO.
 *
 * `redirect_uri` menunjuk ke halaman callback frontend. Backend memvalidasi
 * origin-nya terhadap daftar origin FE yang diizinkan sebelum memakai.
 *
 * `return_path` adalah halaman FE tempat alur dimulai (`/login` atau
 * `/register`) — backend memakainya untuk mengembalikan pesan error ke
 * halaman yang benar kalau SSO gagal.
 */
export function buildSsoStartUrl(): string {
  const redirectUri = `${window.location.origin}${FE_SSO_CALLBACK_PATH}`
  const startUrl = new URL(
    `${API_BASE_URL}${BACKEND_CONFIG.paths.auth.ssoStart}`,
    window.location.origin,
  )
  startUrl.searchParams.set("redirect_uri", redirectUri)
  startUrl.searchParams.set("return_path", window.location.pathname)
  return startUrl.toString()
}
