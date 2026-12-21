/**
 * @lib/groups
 *
 * Utilitas terkait group/role Keycloak. Dipakai oleh ProfilePage
 * dan DashboardPage untuk menampilkan daftar role aktif user.
 *
 * Sumber data: cookie `onegate_at` (access token JWT). Filter bawaan
 * Keycloak untuk role default realm dihilangkan supaya yang tampil
 * hanya role custom organisasi (mis. SINF_Role_KetuaProdi).
 */

const ONE_GATE_ACCESS_COOKIE = "onegate_at"

/**
 * Decode JWT dari cookie dan kumpulkan group/role user. Prefer field
 * `groups` (Keycloak group-membership); fallback ke
 * `realm_access.roles` ketika JWT tidak membawa group.
 */
export function getGroupsFromCookie(): string[] {
  if (typeof document === "undefined") return []

  const match = document.cookie.match(
    new RegExp(`(^|;\\s*)${ONE_GATE_ACCESS_COOKIE}=([^;]*)`),
  )
  const token = match ? match[2] : null
  if (!token) return []

  try {
    const base64Url = token.split(".")[1]
    if (!base64Url) return []
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/")
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join(""),
    )
    const parsed = JSON.parse(jsonPayload)

    if (Array.isArray(parsed.groups) && parsed.groups.length > 0) {
      return parsed.groups
    }

    if (Array.isArray(parsed.realm_access?.roles)) {
      // Filter role bawaan Keycloak agar hanya role custom yang tampil.
      const ignoredRoles = [
        "offline_access",
        "uma_authorization",
        "default-roles-sinf-uinsa",
      ]
      return parsed.realm_access.roles.filter(
        (r: string) => !ignoredRoles.includes(r),
      )
    }

    return []
  } catch (err) {
    console.error("Gagal parse JWT dari cookie:", err)
    return []
  }
}

/**
 * Hapus prefix `/` di depan nama group agar konsisten dengan format
 * `role.code` di database (yang tidak ber-prefix).
 * `/SINF_Role_KetuaProdi` → `SINF_Role_KetuaProdiu`.
 */
export function formatGroupName(group: string): string {
  return group.replace(/^\//, "")
}
