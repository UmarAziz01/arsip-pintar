/**
 * @api/endpoints/api.service
 *
 * Lapisan tipis di atas axios. Setiap method:
 *  - Terima parameter primitif (bukan objek Request) → easier to mock.
 *  - Kembalikan data yang sudah dinormalisasi untuk FE.
 *  - Lempar AxiosError apa adanya agar caller bisa baca response.data.
 *
 * Backend response shapes (lihat backend/app/modules/dokumen/router.py):
 *   POST /api/auth/register     → { id, email }
 *   POST /api/auth/login        → { access_token, refresh_token, token_type, expires_in }
 *   POST /api/auth/refresh      → sama seperti login
 *   GET  /api/auth/me           → { id, nama, email, is_active, created_at, ... }
 *   POST /api/auth/api-keys     → { id_api_key, plain_key, created_at }
 *   GET  /api/auth/api-keys     → [ { id_api_key, created_at, is_active, last_used_at } ]
 *
 *   GET  /api/labels            → [ { id_label, nama_label } ]
 *   GET  /api/tags              → [ { id_tag, nama_tag } ]
 *
 *   POST /api/dokumen/upload    → DokumenUploadResponse (RAM-First)
 *   POST /api/dokumen/extension-upload → { accepted, reason?, dokumen? }
 *   GET  /api/dokumen           → { items, total, skip, limit }
 *   GET  /api/dokumen/{id}      → DokumenOut
 *   PATCH /api/dokumen/{id}     → DokumenOut
 *   DELETE /api/dokumen/{id}    → 204
 *   GET  /api/dokumen/{id}/download-url → { url, expires_in }
 *   GET  /api/dokumen/{id}/raw  → streamed binary
 *
 *   GET  /api/dokumen/search/by-name    → SearchResult[]
 *   GET  /api/dokumen/search/by-metadata → SearchResult[]
 *   GET  /api/dokumen/search/fulltext    → SearchResult[]
 *
 *   GET  /api/dashboard/categories → CategoryStat[]
 *   GET  /api/dashboard/storage    → StorageStat
 */

import axios, { AxiosError } from "axios"
import { api } from "../client"
import { authApi } from "../authClient"
import { API_BASE_URL, BACKEND_CONFIG } from "../config"
import { AUTH_COOKIE, writeCookie } from "@/lib/cookies"

// ======================================================================
// TYPES — selaras dengan backend/app/modules/dokumen/schemas.py
// ======================================================================

export interface AuthUser {
  id: string
  nama: string
  email: string
  semester?: string | null
  is_active: boolean
  created_at: string
  kuota_penyimpanan_byte: number
  penyimpanan_terpakai_byte: number
}

/** Bentuk respons login/refresh (lihat backend TokenOut). */
export interface TokenResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
}

export interface LoginPayload {
  email: string
  password: string
}

export interface LoginResult {
  user: AuthUser
  tokens: TokenResponse
}

export interface RegisterPayload {
  nama: string
  email: string
  password: string
}

export interface RegisterResult {
  id: string
  email: string
}

// ---- API Key ----
export interface ApiKeyCreated {
  id_api_key: number
  plain_key: string
  created_at: string
}

export interface ApiKeyRow {
  id_api_key: number
  created_at: string
  is_active: boolean
  last_used_at: string | null
}

// ---- Label & Tag ----
export interface LabelRow {
  id_label: number
  nama_label: string
}

export interface TagRow {
  id_tag: number
  nama_tag: string
}

// ---- Dokumen ----
export interface DokumenOut {
  id: string
  id_user: string
  /** Nullable: null untuk dokumen PERLU_TINJAUAN (label final belum dipilih). */
  id_label_final: number | null
  nama_file_asli: string
  nama_file_sistem: string
  path_minio: string
  tipe_file: string
  ukuran_byte: number
  /** Status pipeline — lihat @/lib/status.ts. */
  status: string
  sumber_upload: string
  waktu_upload: string
  is_deleted: boolean
  waktu_hapus: string | null
  label_nama: string | null
  /** Label prediksi AI — selalu terisi; untuk PERLU_TINJAUAN jadi acuan
   * user saat mengoreksi label di halaman Upload. */
  label_prediksi_nama: string | null
  tags: string[]
  ocr_akurasi: number | null
  snippet?: string | null
}

export interface DokumenUploadResponse {
  dokumen: DokumenOut
  compressed_size: number
  original_size: number
  confidence: number
  label: string
  /** Status akhir setelah engine selesai. FE pakai ini untuk navigasi
   * (TERKLASIFIKASI → /dokumen, PERLU_TINJAUAN → /upload review-queue). */
  status: string
}

export interface DokumenListResponse {
  items: DokumenOut[]
  total: number
  skip: number
  limit: number
}

export interface ExtensionUploadResponse {
  accepted: boolean
  reason?: string | null
  dokumen?: DokumenOut | null
}

export interface SearchResult {
  id: string
  nama_file_sistem: string
  nama_file_asli: string
  label_nama: string
  tipe_file: string
  waktu_upload: string
  snippet?: string | null
}

// ---- Dashboard ----
export interface CategoryStat {
  label: string
  count: number
  total_bytes: number
}

export interface StorageStat {
  used_bytes: number
  quota_bytes: number
  used_pct: number
  file_count: number
}

// ======================================================================
// ADMIN — selaras dengan backend/app/modules/admin/schemas.py
// ======================================================================

export interface StorageOverview {
  user_count: number
  total_used_reported: number
  total_used_live: number
  total_quota: number
  total_docs: number
  total_dihapus: number
}

export interface UserStorageRow {
  id: string
  nama: string
  email: string
  is_active: boolean
  used_reported: number
  used_live: number
  quota: number
  pct: number
  doc_count: number
  api_key_count: number
}

export interface StatusDistribution {
  status: string
  count: number
}

export interface AdminUserSummary {
  id: string
  nama: string
  email: string
  is_active: boolean
  kuota_penyimpanan_byte: number
  penyimpanan_terpakai_byte: number
  created_at: string
}

export interface AdminUserDetail extends AdminUserSummary {
  doc_count: number
  api_key_count: number
  last_upload_at: string | null
}

export interface AdminApiKeyOut {
  id_api_key: number
  id_user: string
  user_email: string
  user_nama: string
  is_active: boolean
  created_at: string
  last_used_at: string | null
}

export interface AdminApiKeyCreated {
  user_id: string
  user_email: string
  id_api_key: number
  plain_key: string
  created_at: string
}

export interface AdminPasswordResetOut {
  user_id: string
  new_password: string
}

export interface ModelFileInfo {
  filename: string
  exists: boolean
  size_bytes: number
  mtime: string | null
}

export interface ModelStatusOut {
  files: ModelFileInfo[]
  session_loaded: boolean
}

// ---- SSO ----
export interface SsoStatus {
  enabled: boolean
  ready: boolean
  button_label: string
  provider_hint: string
}

export interface SsoExchangeResult {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  created: boolean
  email: string | null
}

export interface SsoConfig {
  enabled: boolean
  ready: boolean
  client_id: string
  client_secret_set: boolean
  client_secret_masked: string
  authorize_url: string
  token_url: string
  userinfo_url: string
  redirect_uri: string
  scopes: string
  allowed_domains: string[]
  button_label: string
  auto_register: boolean
  overridden_fields: string[]
  config_file: string
  has_file_override: boolean
}

export interface SsoConfigUpdate {
  enabled?: boolean
  client_id?: string
  client_secret?: string
  authorize_url?: string
  token_url?: string
  userinfo_url?: string
  redirect_uri?: string
  scopes?: string
  allowed_domains?: string[]
  button_label?: string
  auto_register?: boolean
}

// ---- Google Drive ----
export interface GoogleDriveStatus {
  enabled: boolean
  configured: boolean
  connected: boolean
  google_email: string | null
  root_folder: string | null
  folder_labels: string[]
  synced_count: number
  last_synced_at: string | null
  api_key_present: boolean
  api_key_valid: boolean | null
  drive_api_enabled: boolean | null
  api_key_message: string | null
}

export interface GoogleAuthorizeInfo {
  configured: boolean
  authorize_url: string | null
  client_id: string | null
  redirect_uri: string | null
  scopes: string | null
  api_key_valid: boolean | null
  drive_api_enabled: boolean | null
  message: string
}

export interface GoogleConnectTicket {
  ticket: string
  authorize_url_hint: string
}

export interface GoogleSyncResult {
  total: number
  synced: number
  failed: number
  skipped: number
  message: string
}

export interface GDriveConfig {
  enabled: boolean
  ready: boolean
  api_key_set: boolean
  api_key_masked: string
  client_id: string
  client_secret_set: boolean
  client_secret_masked: string
  redirect_uri: string
  scopes: string
  root_folder: string
  mirror_enabled: boolean
  overridden_fields: string[]
  config_file: string
  has_file_override: boolean
}

export interface GDriveConfigUpdate {
  enabled?: boolean
  api_key?: string
  client_id?: string
  client_secret?: string
  redirect_uri?: string
  scopes?: string
  root_folder?: string
  mirror_enabled?: boolean
}

// ======================================================================
// HELPERS
// ======================================================================

function persistTokens(tokens: TokenResponse): void {
  writeCookie(AUTH_COOKIE.accessToken, tokens.access_token, {
    maxAgeSec: tokens.expires_in,
  })
  writeCookie(AUTH_COOKIE.refreshToken, tokens.refresh_token, {
    maxAgeSec: 7 * 24 * 60 * 60,
  })
}

// ======================================================================
// SERVICE
// ======================================================================

export const apiService = {
  paths: BACKEND_CONFIG.paths,

  // ----- AUTH ----------------------------------------------------------

  async login(payload: LoginPayload): Promise<LoginResult> {
    const { data: tokens } = await authApi.post<TokenResponse>(
      BACKEND_CONFIG.paths.auth.login,
      payload,
    )
    persistTokens(tokens)
    const user = await this.getMe()
    return { user, tokens }
  },

  async register(payload: RegisterPayload): Promise<RegisterResult> {
    const { data } = await authApi.post<RegisterResult>(
      BACKEND_CONFIG.paths.auth.register,
      payload,
    )
    return data
  },

  async logout(): Promise<void> {
    // Backend tidak menyediakan /api/auth/logout eksplisit — FE cukup
    // menghapus cookie token (lihat useAuthStore.clear()).
    return
  },

  async refresh(refreshToken: string): Promise<TokenResponse | null> {
    try {
      const { data } = await authApi.post<TokenResponse>(
        BACKEND_CONFIG.paths.auth.refresh,
        { refresh_token: refreshToken },
      )
      persistTokens(data)
      return data
    } catch (err) {
      if (err instanceof AxiosError && err.response?.status === 401) {
        return null
      }
      throw err
    }
  },

  async getMe(): Promise<AuthUser> {
    const { data } = await api.get<AuthUser>(BACKEND_CONFIG.paths.auth.me)
    return data
  },

  async updateMe(payload: { nama?: string; email?: string }): Promise<AuthUser> {
    const { data } = await api.patch<AuthUser>(BACKEND_CONFIG.paths.auth.me, payload)
    return data
  },

  async changePassword(payload: {
    current_password: string
    new_password: string
  }): Promise<void> {
    await api.post(BACKEND_CONFIG.paths.auth.changePassword, payload)
  },

  // ----- SSO ------------------------------------------------------------

  /** Status SSO publik — menentukan apakah tombol SSO ditampilkan. */
  async getSsoStatus(): Promise<SsoStatus> {
    const { data } = await authApi.get<SsoStatus>(BACKEND_CONFIG.paths.auth.ssoStatus)
    return data
  },

  /**
   * Tukar kode sekali-pakai dari callback SSO menjadi token JWT.
   * Token langsung disimpan ke cookie, lalu `getMe()` untuk ambil profil.
   */
  async exchangeSsoCode(code: string): Promise<LoginResult> {
    const { data } = await authApi.post<SsoExchangeResult>(
      BACKEND_CONFIG.paths.auth.ssoExchange,
      { code },
    )
    persistTokens(data)
    const user = await this.getMe()
    return { user, tokens: data }
  },

  // ----- GOOGLE DRIVE ---------------------------------------------------

  /** Status koneksi Google Drive user yang sedang login. */
  async getGoogleDriveStatus(): Promise<GoogleDriveStatus> {
    const { data } = await api.get<GoogleDriveStatus>(
      BACKEND_CONFIG.paths.google.status,
    )
    return data
  },

  /**
   * Info endpoint authorize Google + health-check API key project.
   */
  async getGoogleAuthorizeInfo(): Promise<GoogleAuthorizeInfo> {
    const { data } = await api.get<GoogleAuthorizeInfo>(
      BACKEND_CONFIG.paths.google.authorize,
    )
    return data
  },

  /**
   * Mulai alur OAuth Google Drive.
   *
   * Backend mengembalikan tiket sekali-pakai; browser lalu diarahkan ke
   * halaman consent Google (top-level navigation, bukan XHR).
   */
  async connectGoogleDrive(): Promise<void> {
    const { data } = await api.post<GoogleConnectTicket>(
      BACKEND_CONFIG.paths.google.connectTicket,
    )
    const url = `${API_BASE_URL}${BACKEND_CONFIG.paths.google.connect}?ticket=${encodeURIComponent(data.ticket)}`
    window.location.href = url
  },

  /** Putuskan akun Google Drive user. */
  async disconnectGoogleDrive(): Promise<void> {
    await api.delete(BACKEND_CONFIG.paths.google.disconnect)
  },

  /** Salin dokumen yang belum tersimpan ke Google Drive. */
  async syncGoogleDrive(): Promise<GoogleSyncResult> {
    const { data } = await api.post<GoogleSyncResult>(
      BACKEND_CONFIG.paths.google.sync,
      null,
      { timeout: 300_000 },
    )
    return data
  },

  // ----- API KEYS ------------------------------------------------------

  async createApiKey(): Promise<ApiKeyCreated> {
    const { data } = await api.post<ApiKeyCreated>(BACKEND_CONFIG.paths.auth.apiKeys)
    return data
  },

  async listApiKeys(): Promise<ApiKeyRow[]> {
    const { data } = await api.get<ApiKeyRow[]>(BACKEND_CONFIG.paths.auth.apiKeys)
    return data
  },

  async revokeApiKey(id: number | string): Promise<void> {
    await api.delete(BACKEND_CONFIG.paths.auth.apiKeyItem(id))
  },

  // ----- LABELS & TAGS -------------------------------------------------

  async getLabels(): Promise<LabelRow[]> {
    const { data } = await api.get<LabelRow[]>(BACKEND_CONFIG.paths.labels)
    return data
  },

  async getTags(): Promise<TagRow[]> {
    const { data } = await api.get<TagRow[]>(BACKEND_CONFIG.paths.tags)
    return data
  },

  // ----- DOKUMEN CRUD ---------------------------------------------------

  async listDokumen(params?: {
    skip?: number
    limit?: number
    label_id?: number
    /** Sertakan PERLU_TINJAUAN — default false (halaman Dokumen hanya TERKLASIFIKASI). */
    include_review?: boolean
  }): Promise<DokumenListResponse> {
    const { data } = await api.get<DokumenListResponse>(BACKEND_CONFIG.paths.dokumen.list, {
      params,
    })
    return data
  },

  async getDokumen(id: string): Promise<DokumenOut> {
    const { data } = await api.get<DokumenOut>(BACKEND_CONFIG.paths.dokumen.item(id))
    return data
  },

  /** Antrian dokumen PERLU_TINJAUAN untuk halaman Upload. */
  async listPerluTinjauan(): Promise<DokumenListResponse> {
    const { data } = await api.get<DokumenListResponse>(
      BACKEND_CONFIG.paths.dokumen.perluTinjauan,
    )
    return data
  },

  /** Konfirmasi/pilih label final untuk dokumen PERLU_TINJAUAN. */
  async konfirmasiLabel(
    id: string,
    payload: { id_label_final: number; nama_file_sistem?: string; tags?: string[] },
  ): Promise<DokumenOut> {
    const { data } = await api.patch<DokumenOut>(
      BACKEND_CONFIG.paths.dokumen.konfirmasiLabel(id),
      payload,
    )
    return data
  },

  async getDownloadUrl(id: string): Promise<{ url: string; expires_in: number }> {
    const { data } = await api.get<{ url: string; expires_in: number }>(
      BACKEND_CONFIG.paths.dokumen.downloadUrl(id),
    )
    return data
  },

  async editDokumen(
    id: string,
    payload: { nama_file_sistem?: string; id_label_final?: number | null; tags?: string[] },
  ): Promise<DokumenOut> {
    const { data } = await api.patch<DokumenOut>(BACKEND_CONFIG.paths.dokumen.item(id), payload)
    return data
  },

  async deleteDokumen(id: string): Promise<void> {
    await api.delete(BACKEND_CONFIG.paths.dokumen.item(id))
  },

  // ----- UPLOAD ---------------------------------------------------------

  /**
   * Upload dari web form (PRD F-UPL-01). `onUploadProgress` dipakai untuk
   * bar progress UI. Backend menjalankan RAM-First engine (OCR + AI) lalu
   * 201 Created.
   */
  async uploadDokumen(
    file: File,
    options?: {
      tags?: string[]
      onUploadProgress?: (e: import("axios").AxiosProgressEvent) => void
    },
  ): Promise<DokumenUploadResponse> {
    const fd = new FormData()
    fd.append("file", file)
    if (options?.tags?.length) fd.append("tags", options.tags.join(","))
    const { data } = await api.post<DokumenUploadResponse>(
      BACKEND_CONFIG.paths.dokumen.upload,
      fd,
      {
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: options?.onUploadProgress,
        timeout: 60_000,
      },
    )
    return data
  },

  /**
   * Upload via ekstensi browser (PRD F-UPL-02). Endpoint tidak melempar
   * error untuk dokumen yang ditolak AI — balas 200 dengan
   * `{accepted:false, reason:...}`. FE baca field ini.
   */
  async uploadExtension(
    file: File,
    options?: { tags?: string[] },
  ): Promise<ExtensionUploadResponse> {
    const fd = new FormData()
    fd.append("file", file)
    if (options?.tags?.length) fd.append("tags", options.tags.join(","))
    const { data } = await api.post<ExtensionUploadResponse>(
      BACKEND_CONFIG.paths.dokumen.extensionUpload,
      fd,
      { headers: { "Content-Type": "multipart/form-data" }, timeout: 60_000 },
    )
    return data
  },

  // ----- SEARCH ---------------------------------------------------------

  async searchByName(q: string): Promise<SearchResult[]> {
    const { data } = await api.get<SearchResult[]>(BACKEND_CONFIG.paths.dokumen.searchByName, {
      params: { q },
    })
    return data
  },

  async searchByMetadata(params: { label_id?: number; tag_id?: number }): Promise<SearchResult[]> {
    const { data } = await api.get<SearchResult[]>(
      BACKEND_CONFIG.paths.dokumen.searchByMetadata,
      { params },
    )
    return data
  },

  async searchFulltext(q: string): Promise<SearchResult[]> {
    const { data } = await api.get<SearchResult[]>(
      BACKEND_CONFIG.paths.dokumen.searchFulltext,
      { params: { q } },
    )
    return data
  },

  // ----- DASHBOARD ------------------------------------------------------

  async getDashboardCategories(): Promise<CategoryStat[]> {
    const { data } = await api.get<CategoryStat[]>(BACKEND_CONFIG.paths.dashboard.categories)
    return data
  },

  async getStorageStats(): Promise<StorageStat> {
    const { data } = await api.get<StorageStat>(BACKEND_CONFIG.paths.dashboard.storage)
    return data
  },

  // ----- ADMIN ---------------------------------------------------------

  /** Storage monitor — agregat total sistem (reported vs live). */
  async getAdminStorageOverview(): Promise<StorageOverview> {
    const { data } = await api.get<StorageOverview>(BACKEND_CONFIG.paths.admin.storageOverview)
    return data
  },

  /** Storage monitor — breakdown per user. */
  async getAdminStorageUsers(): Promise<UserStorageRow[]> {
    const { data } = await api.get<UserStorageRow[]>(BACKEND_CONFIG.paths.admin.storageUsers)
    return data
  },

  /** Storage monitor — distribusi status dokumen. */
  async getAdminStatusDistribution(): Promise<StatusDistribution[]> {
    const { data } = await api.get<StatusDistribution[]>(
      BACKEND_CONFIG.paths.admin.storageStatusDistribution,
    )
    return data
  },

  /** List semua user (admin scope). */
  async listAdminUsers(params?: {
    skip?: number
    limit?: number
    search?: string
  }): Promise<AdminUserSummary[]> {
    const { data } = await api.get<AdminUserSummary[]>(BACKEND_CONFIG.paths.admin.users, {
      params,
    })
    return data
  },

  /** Detail 1 user dengan COUNT dokumen/api_keys (JOIN-only, no schema). */
  async getAdminUser(id: string): Promise<AdminUserDetail> {
    const { data } = await api.get<AdminUserDetail>(BACKEND_CONFIG.paths.admin.userDetail(id))
    return data
  },

  /** Override kuota user. Cap 10 TB diterapkan di backend. */
  async updateAdminUserQuota(id: string, newQuota: number): Promise<AdminUserSummary> {
    const { data } = await api.patch<AdminUserSummary>(
      BACKEND_CONFIG.paths.admin.userQuota(id),
      { kuota_penyimpanan_byte: newQuota },
    )
    return data
  },

  /** Set penyimpanan_terpakai_byte = 0 (drift correction). */
  async resetAdminUserUsage(id: string): Promise<AdminUserSummary> {
    const { data } = await api.post<AdminUserSummary>(
      BACKEND_CONFIG.paths.admin.userResetUsage(id),
    )
    return data
  },

  /** Generate password random baru; plain dikembalikan SEKALI. */
  async resetAdminUserPassword(id: string): Promise<AdminPasswordResetOut> {
    const { data } = await api.post<AdminPasswordResetOut>(
      BACKEND_CONFIG.paths.admin.userResetPassword(id),
    )
    return data
  },

  /** Toggle is_active user (nonaktif = tidak bisa login, data tetap). */
  async setAdminUserActive(id: string, isActive: boolean): Promise<AdminUserSummary> {
    const { data } = await api.patch<AdminUserSummary>(
      BACKEND_CONFIG.paths.admin.userActive(id),
      null,
      { params: { is_active: isActive } },
    )
    return data
  },

  /** List API key semua user (admin scope). */
  async listAdminApiKeys(params?: {
    skip?: number
    limit?: number
    search?: string
    user_id?: string
  }): Promise<AdminApiKeyOut[]> {
    const { data } = await api.get<AdminApiKeyOut[]>(BACKEND_CONFIG.paths.admin.apiKeys, {
      params,
    })
    return data
  },

  /** Generate 1 key untuk 1 user. */
  async createAdminApiKeyForUser(id: string): Promise<AdminApiKeyCreated> {
    const { data } = await api.post<AdminApiKeyCreated>(BACKEND_CONFIG.paths.admin.userApiKeys(id))
    return data
  },

  /** Generate 1 key per user (bulk). Plain key dikembalikan sekali. */
  async createAdminApiKeysBulk(userIds: string[]): Promise<AdminApiKeyCreated[]> {
    const { data } = await api.post<AdminApiKeyCreated[]>(
      BACKEND_CONFIG.paths.admin.apiKeysBulk,
      { user_ids: userIds },
    )
    return data
  },

  /** Deactivate API key (admin override). */
  async deactivateAdminApiKey(id: number): Promise<void> {
    await api.delete(BACKEND_CONFIG.paths.admin.apiKeyItem(id))
  },

  /** Status model files + classifier session. */
  async getModelStatus(): Promise<ModelStatusOut> {
    const { data } = await api.get<ModelStatusOut>(BACKEND_CONFIG.paths.admin.modelsStatus)
    return data
  },

  /**
   * Upload file model.onnx dan/atau model.onnx.data (multipart streaming).
   * Backend pakai chunked read 8 MB + atomic swap + reset classifier
   * session. Timeout besar (30 menit) supaya file 500 MB tidak ke-cut.
   */
  async uploadModel(
    files: { onnx?: File; onnxData?: File },
    options?: {
      onUploadProgress?: (e: import("axios").AxiosProgressEvent) => void
    },
  ): Promise<{ ok: boolean; files: Record<string, { ok: boolean; size_bytes: number }> }> {
    const fd = new FormData()
    if (files.onnx) fd.append("onnx", files.onnx)
    if (files.onnxData) fd.append("onnx_data", files.onnxData)
    const { data } = await api.post(BACKEND_CONFIG.paths.admin.modelsUpload, fd, {
      headers: { "Content-Type": "multipart/form-data" },
      onUploadProgress: options?.onUploadProgress,
      timeout: 30 * 60 * 1000,
    })
    return data
  },

  /** Konfigurasi SSO efektif (env baseline + override file JSON). */
  async getSsoConfig(): Promise<SsoConfig> {
    const { data } = await api.get<SsoConfig>(BACKEND_CONFIG.paths.admin.ssoConfig)
    return data
  },

  /** Simpan override konfigurasi SSO. Field tidak dikirim tidak berubah. */
  async updateSsoConfig(payload: SsoConfigUpdate): Promise<SsoConfig> {
    const { data } = await api.patch<SsoConfig>(BACKEND_CONFIG.paths.admin.ssoConfig, payload)
    return data
  },

  /** Hapus override file — konfigurasi kembali ke nilai environment variable. */
  async resetSsoConfig(): Promise<SsoConfig> {
    const { data } = await api.delete<SsoConfig>(BACKEND_CONFIG.paths.admin.ssoConfig)
    return data
  },

  /** Konfigurasi Google Drive efektif (env + override file JSON). */
  async getGDriveConfig(): Promise<GDriveConfig> {
    const { data } = await api.get<GDriveConfig>(BACKEND_CONFIG.paths.admin.gdriveConfig)
    return data
  },

  /** Simpan override konfigurasi Google Drive. Field tidak dikirim tidak berubah. */
  async updateGDriveConfig(payload: GDriveConfigUpdate): Promise<GDriveConfig> {
    const { data } = await api.patch<GDriveConfig>(
      BACKEND_CONFIG.paths.admin.gdriveConfig,
      payload,
    )
    return data
  },

  /** Hapus override file — konfigurasi kembali ke nilai environment variable. */
  async resetGDriveConfig(): Promise<GDriveConfig> {
    const { data } = await api.delete<GDriveConfig>(BACKEND_CONFIG.paths.admin.gdriveConfig)
    return data
  },
}

// Re-export axios instance untuk kasus khusus (mis. upload streaming).
export { axios }
