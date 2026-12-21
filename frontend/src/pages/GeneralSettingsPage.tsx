import { useState } from "react"
import { useSearchParams } from "react-router-dom"
import {
  Sun,
  Moon,
  Laptop,
  RotateCcw,
  Check,
  Palette,
  Globe,
  HardDrive,
  RefreshCw,
  Link2,
  Unlink,
  FolderTree,
} from "lucide-react"
import { useTheme } from "@/components/providers/theme-provider"
import { Switch } from "@/components/ui/switch"
import { Button } from "@/components/ui/button"
import { useLanguage } from "@/components/providers/language-provider"
import { PageHeader } from "@/components/PageHeader"
import { useCustomTheme, PRESETS } from "@/hooks/use-custom-theme"
import {
  useConnectGoogleDrive,
  useDisconnectGoogleDrive,
  useGoogleAuthorizeInfo,
  useGoogleDriveStatus,
  useSyncGoogleDrive,
} from "@/api/hooks"

export default function GeneralSettingsPage() {
    const { language, setLanguage } = useLanguage()
  const { theme, setTheme } = useTheme()
  const { activePreset, selectPreset, customHex, setCustomColor } = useCustomTheme()

  const [searchParams] = useSearchParams()
  const driveStatus = useGoogleDriveStatus()
  const driveAuth = useGoogleAuthorizeInfo()
  const connectDrive = useConnectGoogleDrive()
  const disconnectDrive = useDisconnectGoogleDrive()
  const syncDrive = useSyncGoogleDrive()

  const driveMessage = searchParams.get("google")
    ? `Google Drive terhubung${searchParams.get("google")?.includes("@") ? ` (${searchParams.get("google")})` : ""}.`
    : searchParams.get("google_error")

  const [isCollapsed, setIsCollapsed] = useState(
    () => localStorage.getItem("sidebar-collapsed") === "true"
  )

  const handleSidebarCollapseToggle = (checked: boolean) => {
    setIsCollapsed(checked)
    localStorage.setItem("sidebar-collapsed", String(checked))
    // CustomEvent ber-detail — Sidebar ambil nilainya langsung dari
    // event.detail, tidak perlu baca ulang localStorage.
    window.dispatchEvent(
      new CustomEvent("sidebar-toggle", { detail: { collapsed: checked } }),
    )
  }

  const handleResetLayout = () => {
    localStorage.clear()
    window.location.reload()
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Pengaturan Tampilan"
        description="Sesuaikan tema, palet warna aksen, dan tata letak Arsip Pintar secara langsung."
      />

      <section className="p-5 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/50 space-y-4">
  <div>
    <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100 flex items-center gap-2">
      <Globe className="h-4 w-4 text-primary" /> Bahasa Sistem
    </h2>
    <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
      Pilih bahasa antarmuka aplikasi.
    </p>
  </div>

  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
    <button
      type="button"
      onClick={() => setLanguage("id")}
      className={`flex items-center justify-between p-3.5 rounded-lg border text-left transition-all ${
        language === "id"
          ? "border-primary bg-primary/10 text-primary font-medium"
          : "border-zinc-200 dark:border-zinc-800 hover:border-zinc-300 dark:hover:border-zinc-700"
      }`}
    >
      <div className="flex items-center gap-2.5">
        <span className="font-bold text-xs bg-zinc-100 dark:bg-zinc-800 px-2 py-1 rounded">
          ID
        </span>
        <span className="text-sm">Bahasa Indonesia</span>
      </div>
      {language === "id" && <Check className="h-4 w-4 text-primary" />}
    </button>

    <button
      type="button"
      onClick={() => setLanguage("en")}
      className={`flex items-center justify-between p-3.5 rounded-lg border text-left transition-all ${
        language === "en"
          ? "border-primary bg-primary/10 text-primary font-medium"
          : "border-zinc-200 dark:border-zinc-800 hover:border-zinc-300 dark:hover:border-zinc-700"
      }`}
    >
      <div className="flex items-center gap-2.5">
        <span className="font-bold text-xs bg-zinc-100 dark:bg-zinc-800 px-2 py-1 rounded">
          EN
        </span>
        <span className="text-sm">English (US)</span>
      </div>
      {language === "en" && <Check className="h-4 w-4 text-primary" />}
    </button>
  </div>
</section>

      {/* Mode Terang / Gelap */}
      <section className="p-5 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/50 space-y-4">
        <div>
          <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100 flex items-center gap-2">
            <Sun className="h-4 w-4 text-primary" /> Tema Portal
          </h2>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Pilih preferensi kontras layar.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          {[
            { mode: "light", label: "Terang", Icon: Sun },
            { mode: "dark", label: "Gelap", Icon: Moon },
            { mode: "system", label: "Sistem", Icon: Laptop },
          ].map(({ mode, label, Icon }) => (
            <button
              key={mode}
              type="button"
              onClick={() => setTheme(mode as any)}
              className={`flex items-center justify-between p-3.5 rounded-lg border text-left transition-all ${
                theme === mode
                  ? "border-primary bg-primary/10 text-primary font-medium"
                  : "border-zinc-200 dark:border-zinc-800 hover:border-zinc-300 dark:hover:border-zinc-700"
              }`}
            >
              <div className="flex items-center gap-2.5">
                <Icon className="h-4 w-4" />
                <span className="text-sm">{label}</span>
              </div>
            </button>
          ))}
        </div>
      </section>

      {/* Pengaturan Warna Aksen (Preset & Custom) */}
      <section className="p-5 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/50 space-y-5">
        <div>
          <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100 flex items-center gap-2">
            <Palette className="h-4 w-4 text-primary" /> Warna Aksen & Tombol
          </h2>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
            Tentukan warna fokus komponen, indikator menu, dan tombol portal.
          </p>
        </div>

        {/* Pilihan 1: Preset Warna */}
        <div className="space-y-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Preset Palet
          </span>
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2.5">
            {PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => selectPreset(preset)}
                className={`flex items-center gap-2.5 p-2 rounded-lg border text-xs font-medium transition-all ${
                  activePreset === preset.id
                    ? "border-primary ring-2 ring-primary/20 bg-zinc-50 dark:bg-zinc-800"
                    : "border-zinc-200 dark:border-zinc-800 hover:border-zinc-300 dark:hover:border-zinc-700"
                }`}
              >
                <span
                  className="h-4 w-4 rounded-full flex items-center justify-center shrink-0"
                  style={{ backgroundColor: preset.color}}
                >
                  {activePreset === preset.id && (
                    <Check className="h-2.5 w-2.5 text-white" />
                  )}
                </span>
                <span className="truncate">{preset.name.split(" ")[0]}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Pilihan 2: Custom Color Picker */}
        <div className="pt-3 border-t border-zinc-100 dark:border-zinc-800/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <span className="text-sm font-medium text-zinc-900 dark:text-zinc-200">
              Custom Hex Color
            </span>
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              Gunakan palet warna bebas sesuai identitas instansi.
            </p>
          </div>

          <div className="flex items-center gap-2">
            <input
              type="color"
              value={customHex}
              onChange={(e) => setCustomColor(e.target.value)}
              className="h-9 w-12 rounded cursor-pointer border border-zinc-200 dark:border-zinc-800 bg-transparent p-1"
            />
            <span className="text-xs font-mono px-2.5 py-1.5 rounded-md border border-zinc-200 dark:border-zinc-800 bg-zinc-50 dark:bg-zinc-900">
              {customHex.toUpperCase()}
            </span>
          </div>
        </div>
      </section>

      {/* Google Drive */}
      <section className="p-5 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/50 space-y-4">
        <div>
          <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100 flex items-center gap-2">
            <HardDrive className="h-4 w-4 text-primary" /> Google Drive
          </h2>
          <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">
            Setiap dokumen yang tersimpan di "Arsip Pintar" ikut disalin ke Google Drive
            Anda, dikelompokkan per label klasifikasi.
          </p>
        </div>

        {driveMessage && (
          <p className="text-xs text-zinc-600 dark:text-zinc-300 rounded-lg border border-zinc-200 dark:border-zinc-800 px-3 py-2">
            {driveMessage}
          </p>
        )}

        {/* Status kredensial project Google Cloud */}
        {driveAuth.data && !driveAuth.data.configured && (
          <div className="rounded-lg border border-amber-200 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/30 px-3 py-2.5 space-y-1">
            <p className="text-xs font-medium text-amber-800 dark:text-amber-300">
              {driveAuth.data.message}
            </p>
            <p className="text-xs text-zinc-600 dark:text-zinc-400">
              Redirect URI yang harus didaftarkan di Google Cloud Console:{" "}
              <span className="font-mono break-all">
                {driveAuth.data.redirect_uri || "—"}
              </span>
            </p>
            <p className="text-xs text-zinc-600 dark:text-zinc-400">
              Admin dapat mengisinya di halaman{" "}
              <span className="font-medium">Admin → Google Drive</span>. Setiap user tetap
              harus mengotorisasi dengan akun Google-nya sendiri — dokumen hanya masuk ke
              Drive milik user tersebut.
            </p>
            {driveAuth.data.authorize_url && (
              <a
                href={driveAuth.data.authorize_url}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-primary hover:underline"
              >
                <Link2 className="h-3.5 w-3.5" /> Buka halaman authorize Google
              </a>
            )}
          </div>
        )}

        {driveStatus.data?.api_key_present && (
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            API key project:{" "}
            {driveStatus.data.api_key_valid ? "valid" : "belum valid"} · Drive API{" "}
            {driveStatus.data.drive_api_enabled ? "aktif" : "belum aktif"}
          </p>
        )}

        {!driveStatus.data?.enabled ? (
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Integrasi Google Drive belum diaktifkan di server ini. Hubungi administrator.
          </p>
        ) : driveStatus.data.connected ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                  {driveStatus.data.google_email || "Akun Google terhubung"}
                </p>
                <p className="text-xs text-zinc-500 dark:text-zinc-400 flex items-center gap-1.5 mt-0.5">
                  <FolderTree className="h-3.5 w-3.5" />
                  {driveStatus.data.root_folder} / {"KRS, KHS, Transkrip, Sertifikat"} ·{" "}
                  {driveStatus.data.synced_count} dokumen tersalin
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => syncDrive.mutate()}
                  disabled={syncDrive.isPending}
                  className="text-xs"
                >
                  <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
                  {syncDrive.isPending ? "Menyinkronkan…" : "Sinkronkan"}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => disconnectDrive.mutate()}
                  disabled={disconnectDrive.isPending}
                  className="text-xs"
                >
                  <Unlink className="mr-1.5 h-3.5 w-3.5" /> Putuskan
                </Button>
              </div>
            </div>
            {syncDrive.data && (
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                {syncDrive.data.message}
              </p>
            )}
            {syncDrive.error && (
              <p className="text-xs text-red-600 dark:text-red-400">
                Sinkronisasi gagal: {(syncDrive.error as Error).message}
              </p>
            )}
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              onClick={() => connectDrive.mutate()}
              disabled={connectDrive.isPending}
              className="text-xs"
            >
              <Link2 className="mr-1.5 h-3.5 w-3.5" />
              {connectDrive.isPending ? "Menghubungkan…" : "Hubungkan Google Drive"}
            </Button>
            {connectDrive.error && (
              <p className="text-xs text-red-600 dark:text-red-400">
                {(connectDrive.error as Error).message}
              </p>
            )}
          </div>
        )}
      </section>

      {/* Navigasi & Reset */}
      <section className="p-5 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-900/50 space-y-4">
        <div>
          <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">
            Navigasi & Sidebar
          </h2>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Atur tata letak bar samping dan status default.
          </p>
        </div>

        <div className="flex items-center justify-between py-2 border-b border-zinc-100 dark:border-zinc-800/60">
          <div>
            <span className="text-sm font-medium text-zinc-900 dark:text-zinc-200">
              Mode Sidebar Mini
            </span>
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              Tampilkan icon saja secara default.
            </p>
          </div>
          <Switch
            checked={isCollapsed}
            onCheckedChange={handleSidebarCollapseToggle}
          />
        </div>

        <div className="flex items-center justify-between pt-2">
          <div>
            <span className="text-sm font-medium text-zinc-900 dark:text-zinc-200">
              Reset Pengaturan Tampilan
            </span>
            <p className="text-xs text-zinc-500 dark:text-zinc-400">
              Kembalikan semua warna dan status layout ke konfigurasi awal.
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={handleResetLayout}
            className="text-xs"
          >
            <RotateCcw className="mr-1.5 h-3.5 w-3.5" /> Reset
          </Button>
        </div>
      </section>
    </div>
  )
}