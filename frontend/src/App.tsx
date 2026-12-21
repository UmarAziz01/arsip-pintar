import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom"
import { ThemeProvider } from "@/components/providers/theme-provider"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import LoginPage from "@/pages/auth/LoginPage"
import RegisterPage from "@/pages/auth/RegisterPage"
import SsoCallbackPage from "@/pages/auth/SsoCallbackPage"
import DashboardPage from "@/pages/DashboardPage"
import DokumenListPage from "@/pages/dokumen/DokumenListPage"
import UploadPage from "@/pages/dokumen/UploadPage"
import DokumenDetailPage from "@/pages/dokumen/DokumenDetailPage"
import DokumenViewPage from "@/pages/dokumen/DokumenViewPage"
import SearchPage from "@/pages/SearchPage"
import ApiKeyPage from "@/pages/ApiKeyPage"
import ProfilePage from "@/pages/ProfilePage"
import AuthLayoutRoute from "@/components/layouts/AuthLayoutRoute"
import ProtectedRoute from "@/components/auth/ProtectedRoute"
import AdminRoute from "@/components/auth/AdminRoute"
import { AuthSessionBridge } from "@/components/auth/AuthSessionBridge"
import MainLayout from "@/components/layouts/MainLayout"
import NotFoundPage from "@/pages/NotFoundPage"
import GeneralSettingsPage from "./pages/GeneralSettingsPage"
import AdminStoragePage from "@/pages/admin/AdminStoragePage"
import AdminUsersPage from "@/pages/admin/AdminUsersPage"
import AdminUserDetailPage from "@/pages/admin/AdminUserDetailPage"
import AdminApiKeysPage from "@/pages/admin/AdminApiKeysPage"
import AdminModelsPage from "@/pages/admin/AdminModelsPage"
import AdminSsoSettingsPage from "@/pages/admin/AdminSsoSettingsPage"
import AdminGDriveSettingsPage from "@/pages/admin/AdminGDriveSettingsPage"
import ActivatePage from "@/pages/ActivatePage"
import ForgotPasswordPage from "@/pages/ForgotPasswordPage"
import ResetPasswordPage from "@/pages/ResetPasswordPage"
import VerifyEmailChangePage from "@/pages/VerifyEmailChangePage"
import { UploadProvider } from "@/components/upload/UploadProvider"
import { GlobalDropZone } from "@/components/upload/GlobalDropZone"
import { UploadToaster } from "@/components/upload/UploadToaster"
import "./sidebar.css"

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: Infinity,
      gcTime: Infinity,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      retry: false,
    },
  },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <UploadProvider>
        <ThemeProvider defaultTheme="light" storageKey="onegate-ui-theme">
          <BrowserRouter>
            <AuthSessionBridge />
            <Routes>
              <Route path="/" element={<Navigate to="/beranda" replace />} />
              <Route path="/activate" element={<ActivatePage />} />
              <Route path="/forgot-password" element={<ForgotPasswordPage />} />
              <Route path="/reset-password" element={<ResetPasswordPage />} />
              <Route path="/verify-email-change" element={<VerifyEmailChangePage />} />
              {/* Callback SSO — pubblic, di luar ProtectedRoute. */}
              <Route path="/sso/callback" element={<SsoCallbackPage />} />

              <Route element={<AuthLayoutRoute />}>
                <Route path="/login" element={<LoginPage />} />
                <Route path="/register" element={<RegisterPage />} />
              </Route>

              <Route element={<ProtectedRoute />}>
                <Route element={<MainLayout />}>
                  <Route path="/beranda" element={<DashboardPage />} />
                  <Route path="/dokumen" element={<DokumenListPage />} />
                  <Route path="/unggah" element={<UploadPage />} />
                  <Route path="/dokumen/view/:id" element={<DokumenViewPage />} />
                  <Route path="/dokumen/:id" element={<DokumenDetailPage />} />
                  <Route path="/pencarian" element={<SearchPage />} />
                  <Route path="/kunci" element={<ApiKeyPage />} />
                  <Route path="/profil" element={<ProfilePage />} />
                  <Route path="/settings" element={<GeneralSettingsPage />} />
                </Route>

                {/* Halaman admin — gate tambahan di AdminRoute (cek email). */}
                <Route element={<AdminRoute />}>
                  <Route element={<MainLayout />}>
                    <Route path="/admin" element={<Navigate to="/admin/storage" replace />} />
                    <Route path="/admin/storage" element={<AdminStoragePage />} />
                    <Route path="/admin/users" element={<AdminUsersPage />} />
                    <Route path="/admin/users/:id" element={<AdminUserDetailPage />} />
                    <Route path="/admin/api-keys" element={<AdminApiKeysPage />} />
                    <Route path="/admin/models" element={<AdminModelsPage />} />
                    <Route path="/admin/sso" element={<AdminSsoSettingsPage />} />
                    <Route path="/admin/gdrive" element={<AdminGDriveSettingsPage />} />
                  </Route>
                </Route>
              </Route>

              <Route path="*" element={<NotFoundPage />} />
            </Routes>

            {/* Global drag-drop overlay + toaster notifikasi upload. */}
            <GlobalDropZone />
            <UploadToaster />
          </BrowserRouter>
        </ThemeProvider>
      </UploadProvider>
    </QueryClientProvider>
  )
}
