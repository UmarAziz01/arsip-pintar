/**
 * @api/hooks
 *
 * React Query hooks tipis di atas apiService. Dipakai oleh halaman & store.
 *
 * qkAuth (query keys): gunakan konstanta agar key konsisten saat
 * invalidate/remove dari tempat lain.
 */

import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
} from "@tanstack/react-query"

import { useAuthStore } from "@/stores/useAuthStore"
import {
  apiService,
  type AuthUser,
  type LoginPayload,
  type RegisterPayload,
  type ApiKeyRow,
  type LabelRow,
  type TagRow,
  type DokumenListResponse,
  type DokumenOut,
  type DokumenUploadResponse,
  type CategoryStat,
  type StorageStat,
  type SearchResult,
  type ExtensionUploadResponse,
  type StorageOverview,
  type UserStorageRow,
  type StatusDistribution,
  type AdminUserSummary,
  type AdminUserDetail,
  type AdminApiKeyOut,
  type AdminApiKeyCreated,
  type AdminPasswordResetOut,
  type ModelStatusOut,
  type GDriveConfig,
  type GDriveConfigUpdate,
  type SsoConfig,
  type SsoConfigUpdate,
  type SsoStatus,
  type GoogleAuthorizeInfo,
  type GoogleDriveStatus,
  type GoogleSyncResult,
} from "./endpoints/api.service"

// ======================================================================
// QUERY KEYS
// ======================================================================

export const qkAuth = {
  me: ["auth", "me"] as const,
  ssoStatus: ["auth", "sso-status"] as const,
}

export const qkApiKeys = {
  list: ["auth", "api-keys"] as const,
}

export const qkGoogleDrive = {
  status: ["auth", "google-drive"] as const,
  authorize: ["auth", "google-drive", "authorize"] as const,
}

export const qkMaster = {
  labels: ["labels"] as const,
  tags: ["tags"] as const,
}

export const qkDokumen = {
  list: (params?: { skip?: number; limit?: number; label_id?: number; include_review?: boolean }) =>
    ["dokumen", "list", params ?? {}] as const,
  item: (id: string) => ["dokumen", "item", id] as const,
  reviewQueue: ["dokumen", "review-queue"] as const,
}

export const qkDashboard = {
  categories: ["dashboard", "categories"] as const,
  storage: ["dashboard", "storage"] as const,
}

// Query keys admin — semua dimulai ["admin", ...] supaya gampang
// invalidate semua cache admin sekaligus kalau perlu.
export const qkAdmin = {
  storageOverview: ["admin", "storage-overview"] as const,
  storageUsers: ["admin", "storage-users"] as const,
  statusDistribution: ["admin", "status-distribution"] as const,
  users: (params?: { search?: string }) => ["admin", "users", params ?? {}] as const,
  user: (id: string | null | undefined) => ["admin", "user", id ?? "_"] as const,
  apiKeys: (params?: { search?: string; user_id?: string }) =>
    ["admin", "api-keys", params ?? {}] as const,
  modelStatus: ["admin", "model-status"] as const,
  ssoConfig: ["admin", "sso-config"] as const,
  gdriveConfig: ["admin", "gdrive-config"] as const,
}

// ======================================================================
// AUTH
// ======================================================================

export function useMe(
  options?: Omit<UseQueryOptions<{ user: AuthUser }>, "queryKey" | "queryFn"> & { skip?: boolean },
) {
  const { skip, ...rest } = options ?? {}
  return useQuery<{ user: AuthUser }>({
    queryKey: qkAuth.me,
    queryFn: async () => ({ user: await apiService.getMe() }),
    enabled: !skip,
    staleTime: 30_000,
    retry: (count, err) => {
      const status = (err as { response?: { status?: number } })?.response?.status
      if (status === 401 || status === 403) return false
      return count < 1
    },
    ...rest,
  })
}

export function useLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: LoginPayload) => apiService.login(payload),
    onSuccess: ({ user }) => {
      qc.setQueryData(qkAuth.me, { user })
    },
  })
}

export function useRegister() {
  return useMutation({
    mutationFn: (payload: RegisterPayload) => apiService.register(payload),
  })
}

export function useLogout() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => apiService.logout(),
    onSettled: () => {
      qc.removeQueries({ queryKey: qkAuth.me })
    },
  })
}

export function useUpdateProfile() {
  const qc = useQueryClient()
  const { updateUser } = useAuthStore()
  return useMutation({
    mutationFn: (payload: { nama?: string; email?: string }) =>
      apiService.updateMe(payload),
    onSuccess: (user) => {
      // Sync FE auth store + React Query cache agar Sidebar, dashboard,
      // dan pemanggil useMe() lainnya langsung melihat nilai baru.
      updateUser(user)
      qc.setQueryData(qkAuth.me, { user })
    },
  })
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (payload: { current_password: string; new_password: string }) =>
      apiService.changePassword(payload),
  })
}

// ======================================================================
// SSO (OIDC)
// ======================================================================

/** Status SSO publik — dipakai LoginPage untuk menampilkan tombol SSO. */
export function useSsoStatus() {
  return useQuery<SsoStatus>({
    queryKey: qkAuth.ssoStatus,
    queryFn: () => apiService.getSsoStatus(),
    // Status jarang berubah; tapi tetap di-refetch saat FE dibuka agar
    // admin yang baru mengaktifkan SSO langsung terlihat.
    staleTime: 60_000,
    retry: false,
  })
}

/** Tukar kode SSO (dari callback) jadi sesi login. */
export function useSsoExchange() {
  const qc = useQueryClient()
  const { setCurrentUser } = useAuthStore()
  return useMutation({
    mutationFn: (code: string) => apiService.exchangeSsoCode(code),
    onSuccess: ({ user }) => {
      setCurrentUser(user)
      qc.setQueryData(qkAuth.me, { user })
    },
  })
}

// ======================================================================
// GOOGLE DRIVE (per-user)
// ======================================================================

/** Status koneksi Google Drive user. */
export function useGoogleDriveStatus() {
  return useQuery<GoogleDriveStatus>({
    queryKey: qkGoogleDrive.status,
    queryFn: () => apiService.getGoogleDriveStatus(),
    staleTime: 30_000,
    retry: false,
  })
}

/** Info endpoint authorize Google + health-check API key project. */
export function useGoogleAuthorizeInfo() {
  return useQuery<GoogleAuthorizeInfo>({
    queryKey: qkGoogleDrive.authorize,
    queryFn: () => apiService.getGoogleAuthorizeInfo(),
    staleTime: 30_000,
    retry: false,
  })
}

/** Hubungkan akun Google Drive (mengarahkan browser ke consent Google). */
export function useConnectGoogleDrive() {
  return useMutation<void, Error>({
    mutationFn: () => apiService.connectGoogleDrive(),
  })
}

/** Putuskan akun Google Drive. */
export function useDisconnectGoogleDrive() {
  const qc = useQueryClient()
  return useMutation<void, Error>({
    mutationFn: () => apiService.disconnectGoogleDrive(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkGoogleDrive.status })
    },
  })
}

/** Sinkronkan dokumen lama ke Google Drive. */
export function useSyncGoogleDrive() {
  const qc = useQueryClient()
  return useMutation<GoogleSyncResult, Error>({
    mutationFn: () => apiService.syncGoogleDrive(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkGoogleDrive.status })
    },
  })
}

// ======================================================================
// API KEYS (untuk ekstensi browser)
// ======================================================================

export function useApiKeys() {
  return useQuery<ApiKeyRow[]>({
    queryKey: qkApiKeys.list,
    queryFn: () => apiService.listApiKeys(),
    staleTime: 30_000,
  })
}

export function useCreateApiKey() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => apiService.createApiKey(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkApiKeys.list })
    },
  })
}

export function useRevokeApiKey() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number | string) => apiService.revokeApiKey(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkApiKeys.list })
    },
  })
}

// ======================================================================
// LABELS & TAGS
// ======================================================================

export function useLabels() {
  return useQuery<LabelRow[]>({
    queryKey: qkMaster.labels,
    queryFn: () => apiService.getLabels(),
    staleTime: 5 * 60_000,
  })
}

export function useTags() {
  return useQuery<TagRow[]>({
    queryKey: qkMaster.tags,
    queryFn: () => apiService.getTags(),
    staleTime: 60_000,
  })
}

// ======================================================================
// DOKUMEN
// ======================================================================

export function useDokumenList(params?: {
  skip?: number
  limit?: number
  label_id?: number
  include_review?: boolean
}) {
  return useQuery<DokumenListResponse>({
    queryKey: qkDokumen.list(params),
    queryFn: () => apiService.listDokumen(params),
    staleTime: 30_000,
  })
}

/** Antrian dokumen PERLU_TINJAUAN untuk halaman Upload. */
export function useReviewQueue() {
  return useQuery<DokumenListResponse>({
    queryKey: qkDokumen.reviewQueue,
    queryFn: () => apiService.listPerluTinjauan(),
    staleTime: 15_000,
  })
}

export function useDokumen(id: string | null) {
  return useQuery<DokumenOut>({
    queryKey: qkDokumen.item(id ?? "_"),
    queryFn: () => apiService.getDokumen(id as string),
    enabled: Boolean(id),
    staleTime: 30_000,
  })
}

export function useUploadDokumen() {
  const qc = useQueryClient()
  return useMutation<DokumenUploadResponse, Error, { file: File; tags?: string[] }>({
    mutationFn: ({ file, tags }) => apiService.uploadDokumen(file, { tags }),
    onSuccess: (res) => {
      // Pipeline baru: upload bisa menghasilkan TERKLASIFIKASI atau
      // PERLU_TINJAUAN tergantung confidence. Invalidate keduanya.
      qc.invalidateQueries({ queryKey: ["dokumen", "list"] })
      qc.invalidateQueries({ queryKey: qkDokumen.reviewQueue })
      qc.invalidateQueries({ queryKey: qkDashboard.categories })
      qc.invalidateQueries({ queryKey: qkDashboard.storage })
      // Expose status ke caller lewat mutation state — pakai onSuccess
      // mengembalikan res agar caller bisa navigasi.
      return res
    },
  })
}

export function useExtensionUpload() {
  const qc = useQueryClient()
  return useMutation<ExtensionUploadResponse, Error, { file: File; tags?: string[] }>({
    mutationFn: ({ file, tags }) => apiService.uploadExtension(file, { tags }),
    onSuccess: (res) => {
      if (res.accepted) {
        qc.invalidateQueries({ queryKey: ["dokumen", "list"] })
        qc.invalidateQueries({ queryKey: qkDashboard.categories })
        qc.invalidateQueries({ queryKey: qkDashboard.storage })
      }
    },
  })
}

export function useEditDokumen() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: {
      id: string
      payload: {
        nama_file_sistem?: string
        id_label_final?: number | null
        tags?: string[]
      }
    }) => apiService.editDokumen(vars.id, vars.payload),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: qkDokumen.item(vars.id) })
      qc.invalidateQueries({ queryKey: ["dokumen", "list"] })
    },
  })
}

/** Konfirmasi label final untuk dokumen PERLU_TINJAUAN. */
export function useKonfirmasiLabel() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: {
      id: string
      id_label_final: number
      nama_file_sistem?: string
      tags?: string[]
    }) => apiService.konfirmasiLabel(vars.id, vars),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: qkDokumen.item(vars.id) })
      qc.invalidateQueries({ queryKey: ["dokumen", "list"] })
      qc.invalidateQueries({ queryKey: qkDokumen.reviewQueue })
      qc.invalidateQueries({ queryKey: qkDashboard.categories })
    },
  })
}

export function useDeleteDokumen() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => apiService.deleteDokumen(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dokumen", "list"] })
      qc.invalidateQueries({ queryKey: qkDashboard.categories })
      qc.invalidateQueries({ queryKey: qkDashboard.storage })
    },
  })
}

export function useDownloadUrl(id: string | null) {
  return useQuery<{ url: string; expires_in: number }>({
    queryKey: ["dokumen", "download-url", id ?? "_"],
    queryFn: () => apiService.getDownloadUrl(id as string),
    // enabled: Boolean(id),
    enabled: false,
    staleTime: 0,
    refetchOnMount: "always",
  })
}

// ======================================================================
// SEARCH
// ======================================================================

export function useSearchByName(q: string) {
  return useQuery<SearchResult[]>({
    queryKey: ["search", "by-name", q],
    queryFn: () => apiService.searchByName(q),
    enabled: q.trim().length > 0,
    staleTime: 10_000,
  })
}

export function useSearchByMetadata(params: { label_id?: number; tag_id?: number }) {
  return useQuery<SearchResult[]>({
    queryKey: ["search", "by-metadata", params],
    queryFn: () => apiService.searchByMetadata(params),
    enabled: Boolean(params.label_id || params.tag_id),
  })
}

export function useSearchFulltext(q: string) {
  return useQuery<SearchResult[]>({
    queryKey: ["search", "fulltext", q],
    queryFn: () => apiService.searchFulltext(q),
    enabled: q.trim().length >= 2,
    staleTime: 10_000,
  })
}

// ======================================================================
// DASHBOARD
// ======================================================================

export function useDashboardCategories() {
  return useQuery<CategoryStat[]>({
    queryKey: qkDashboard.categories,
    queryFn: () => apiService.getDashboardCategories(),
    staleTime: 60_000,
  })
}

export function useStorageStats() {
  return useQuery<StorageStat>({
    queryKey: qkDashboard.storage,
    queryFn: () => apiService.getStorageStats(),
    staleTime: 60_000,
  })
}

// ======================================================================
// ADMIN
// ======================================================================

export function useAdminStorageOverview() {
  return useQuery<StorageOverview>({
    queryKey: qkAdmin.storageOverview,
    queryFn: () => apiService.getAdminStorageOverview(),
    staleTime: 30_000,
  })
}

export function useAdminStorageUsers() {
  return useQuery<UserStorageRow[]>({
    queryKey: qkAdmin.storageUsers,
    queryFn: () => apiService.getAdminStorageUsers(),
    staleTime: 30_000,
  })
}

export function useAdminStatusDistribution() {
  return useQuery<StatusDistribution[]>({
    queryKey: qkAdmin.statusDistribution,
    queryFn: () => apiService.getAdminStatusDistribution(),
    staleTime: 30_000,
  })
}

export function useAdminUsers(search?: string) {
  return useQuery<AdminUserSummary[]>({
    queryKey: qkAdmin.users({ search }),
    queryFn: () =>
      apiService.listAdminUsers({ limit: 200, search: search?.trim() || undefined }),
    staleTime: 30_000,
  })
}

export function useAdminUser(id: string | null | undefined) {
  return useQuery<AdminUserDetail>({
    queryKey: qkAdmin.user(id),
    queryFn: () => apiService.getAdminUser(id as string),
    enabled: Boolean(id),
    staleTime: 30_000,
  })
}

export function useUpdateAdminUserQuota() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { id: string; newQuota: number }) =>
      apiService.updateAdminUserQuota(vars.id, vars.newQuota),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: qkAdmin.users() })
      qc.invalidateQueries({ queryKey: qkAdmin.user(vars.id) })
      qc.invalidateQueries({ queryKey: qkAdmin.storageOverview })
      qc.invalidateQueries({ queryKey: qkAdmin.storageUsers })
    },
  })
}

export function useResetAdminUserUsage() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => apiService.resetAdminUserUsage(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: qkAdmin.users() })
      qc.invalidateQueries({ queryKey: qkAdmin.user(id) })
      qc.invalidateQueries({ queryKey: qkAdmin.storageOverview })
      qc.invalidateQueries({ queryKey: qkAdmin.storageUsers })
    },
  })
}

export function useResetAdminUserPassword() {
  const qc = useQueryClient()
  return useMutation<AdminPasswordResetOut, Error, string>({
    mutationFn: (id: string) => apiService.resetAdminUserPassword(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: qkAdmin.user(id) })
    },
  })
}

export function useSetAdminUserActive() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { id: string; isActive: boolean }) =>
      apiService.setAdminUserActive(vars.id, vars.isActive),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: qkAdmin.users() })
      qc.invalidateQueries({ queryKey: qkAdmin.user(vars.id) })
      qc.invalidateQueries({ queryKey: qkAdmin.storageOverview })
      qc.invalidateQueries({ queryKey: qkAdmin.storageUsers })
    },
  })
}

export function useAdminApiKeys(params?: { search?: string; user_id?: string }) {
  return useQuery<AdminApiKeyOut[]>({
    queryKey: qkAdmin.apiKeys(params),
    queryFn: () =>
      apiService.listAdminApiKeys({
        limit: 200,
        search: params?.search?.trim() || undefined,
        user_id: params?.user_id,
      }),
    staleTime: 30_000,
  })
}

export function useCreateAdminApiKeyForUser() {
  const qc = useQueryClient()
  return useMutation<AdminApiKeyCreated, Error, string>({
    mutationFn: (id: string) => apiService.createAdminApiKeyForUser(id),
    onSuccess: (_data, id) => {
      qc.invalidateQueries({ queryKey: qkAdmin.apiKeys({ user_id: id }) })
      qc.invalidateQueries({ queryKey: qkAdmin.user(id) })
    },
  })
}

export function useCreateAdminApiKeysBulk() {
  const qc = useQueryClient()
  return useMutation<AdminApiKeyCreated[], Error, string[]>({
    mutationFn: (userIds: string[]) => apiService.createAdminApiKeysBulk(userIds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.apiKeys() })
      qc.invalidateQueries({ queryKey: qkAdmin.users() })
    },
  })
}

export function useDeactivateAdminApiKey() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => apiService.deactivateAdminApiKey(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.apiKeys() })
    },
  })
}

export function useModelStatus() {
  return useQuery<ModelStatusOut>({
    queryKey: qkAdmin.modelStatus,
    queryFn: () => apiService.getModelStatus(),
    staleTime: 30_000,
  })
}

export function useUploadModel() {
  const qc = useQueryClient()
  return useMutation<
    { ok: boolean; files: Record<string, { ok: boolean; size_bytes: number }> },
    Error,
    {
      files: { onnx?: File; onnxData?: File }
      onUploadProgress?: (e: import("axios").AxiosProgressEvent) => void
    }
  >({
    mutationFn: ({ files, onUploadProgress }) =>
      apiService.uploadModel(files, { onUploadProgress }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.modelStatus })
    },
  })
}

// ======================================================================
// ADMIN — KONFIGURASI SSO
// ======================================================================

export function useAdminSsoConfig() {
  return useQuery<SsoConfig>({
    queryKey: qkAdmin.ssoConfig,
    queryFn: () => apiService.getSsoConfig(),
    staleTime: 30_000,
  })
}

export function useUpdateAdminSsoConfig() {
  const qc = useQueryClient()
  return useMutation<SsoConfig, Error, SsoConfigUpdate>({
    mutationFn: (payload: SsoConfigUpdate) => apiService.updateSsoConfig(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.ssoConfig })
      qc.invalidateQueries({ queryKey: qkAuth.ssoStatus })
    },
  })
}

export function useResetAdminSsoConfig() {
  const qc = useQueryClient()
  return useMutation<SsoConfig, Error, void>({
    mutationFn: () => apiService.resetSsoConfig(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.ssoConfig })
      qc.invalidateQueries({ queryKey: qkAuth.ssoStatus })
    },
  })
}

export function useAdminGDriveConfig() {
  return useQuery<GDriveConfig>({
    queryKey: qkAdmin.gdriveConfig,
    queryFn: () => apiService.getGDriveConfig(),
    staleTime: 30_000,
  })
}

export function useUpdateAdminGDriveConfig() {
  const qc = useQueryClient()
  return useMutation<GDriveConfig, Error, GDriveConfigUpdate>({
    mutationFn: (payload: GDriveConfigUpdate) => apiService.updateGDriveConfig(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.gdriveConfig })
      qc.invalidateQueries({ queryKey: qkGoogleDrive.status })
      qc.invalidateQueries({ queryKey: qkGoogleDrive.authorize })
    },
  })
}

export function useResetAdminGDriveConfig() {
  const qc = useQueryClient()
  return useMutation<GDriveConfig, Error, void>({
    mutationFn: () => apiService.resetGDriveConfig(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qkAdmin.gdriveConfig })
      qc.invalidateQueries({ queryKey: qkGoogleDrive.status })
      qc.invalidateQueries({ queryKey: qkGoogleDrive.authorize })
    },
  })
}
