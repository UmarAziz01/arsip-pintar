import { useEffect, useState } from "react"
import {
  KeyRound,
  ShieldCheck,
  RotateCcw,
  Save,
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
} from "lucide-react"

import { PageHeader } from "@/components/PageHeader"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Badge } from "@/components/ui/badge"
import { Switch } from "@/components/ui/switch"
import { Spinner } from "@/components/Spinner"
import {
  useAdminGDriveConfig,
  useResetAdminGDriveConfig,
  useUpdateAdminGDriveConfig,
} from "@/api/hooks"
import type { GDriveConfigUpdate } from "@/api/endpoints/api.service"

interface FormState {
  enabled: boolean
  api_key: string
  client_id: string
  client_secret: string
  redirect_uri: string
  scopes: string
  root_folder: string
  mirror_enabled: boolean
}

const EMPTY_FORM: FormState = {
  enabled: false,
  api_key: "",
  client_id: "",
  client_secret: "",
  redirect_uri: "",
  scopes: "https://www.googleapis.com/auth/drive.file",
  root_folder: "Arsip Pintar",
  mirror_enabled: true,
}

export default function AdminGDriveSettingsPage() {
  const configQ = useAdminGDriveConfig()
  const updateM = useUpdateAdminGDriveConfig()
  const resetM = useResetAdminGDriveConfig()

  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const [loaded, setLoaded] = useState(false)
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null)

  // Isi form dari config server sekali config tersedia.
  useEffect(() => {
    if (!configQ.data || loaded) return
    const c = configQ.data
    setForm({
      enabled: c.enabled,
      // Secret & API key tidak pernah dikirim balik apa adanya ke FE.
      api_key: "",
      client_id: c.client_id,
      client_secret: "",
      redirect_uri: c.redirect_uri,
      scopes: c.scopes,
      root_folder: c.root_folder,
      mirror_enabled: c.mirror_enabled,
    })
    setLoaded(true)
  }, [configQ.data, loaded])

  const setField = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }))

  const handleSave = () => {
    setBanner(null)
    const payload: GDriveConfigUpdate = {
      enabled: form.enabled,
      client_id: form.client_id.trim(),
      redirect_uri: form.redirect_uri.trim(),
      scopes: form.scopes.trim(),
      root_folder: form.root_folder.trim(),
      mirror_enabled: form.mirror_enabled,
    }
    // API key hanya dikirim kalau admin mengetik yang baru.
    if (form.api_key.trim()) {
      payload.api_key = form.api_key.trim()
    }
    // Secret hanya dikirim kalau admin mengetik yang baru.
    if (form.client_secret.trim()) {
      payload.client_secret = form.client_secret.trim()
    }

    updateM.mutate(payload, {
      onSuccess: (cfg) => {
        setBanner({
          kind: "ok",
          text: cfg.ready
            ? "Konfigurasi Google Drive disimpan. User sudah bisa connect lewat halaman Pengaturan."
            : "Konfigurasi disimpan, tapi belum lengkap — lengkapi Client ID, Client Secret, dan Redirect URI.",
        })
        setField("client_secret", "")
        setField("api_key", "")
        configQ.refetch()
      },
      onError: (err) => {
        const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        setBanner({ kind: "err", text: detail ?? "Gagal menyimpan konfigurasi Google Drive." })
      },
    })
  }

  const handleReset = () => {
    setBanner(null)
    resetM.mutate(undefined, {
      onSuccess: () => {
        setBanner({
          kind: "ok",
          text: "Override file dihapus. Konfigurasi kembali ke nilai environment variable.",
        })
        setForm(EMPTY_FORM)
        setLoaded(false)
        configQ.refetch()
      },
      onError: () =>
        setBanner({ kind: "err", text: "Gagal menghapus override konfigurasi Google Drive." }),
    })
  }

  const cfg = configQ.data

  return (
    <div className="p-6 space-y-6">
      <PageHeader
        title="Google Drive Settings"
        description="Konfigurasi integrasi Google Drive. Nilai di sini menimpa environment variable."
        icon={ShieldCheck}
      />

      {banner && (
        <div
          className={
            banner.kind === "ok"
              ? "rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700 dark:border-emerald-900/40 dark:bg-emerald-950/30 dark:text-emerald-300"
              : "rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900/40 dark:bg-red-950/30 dark:text-red-300"
          }
        >
          {banner.text}
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Status Konfigurasi</CardTitle>
          <CardDescription>
            Konfigurasi efektif = environment variable + override file. Override file menang.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {configQ.isLoading ? (
            <Spinner size="md" />
          ) : !cfg ? (
            <p className="text-sm text-muted-foreground">Gagal memuat konfigurasi.</p>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={cfg.enabled ? "default" : "outline"}>
                  {cfg.enabled ? "Enabled" : "Disabled"}
                </Badge>
                <Badge variant={cfg.ready ? "default" : "outline"}>
                  {cfg.ready ? "Siap dipakai" : "Belum lengkap"}
                </Badge>
                {cfg.has_file_override ? (
                  <Badge variant="secondary">Override file aktif</Badge>
                ) : (
                  <Badge variant="outline">Meng memakai env</Badge>
                )}
              </div>

              <div className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
                <div>
                  <span className="font-medium text-foreground">File override:</span>{" "}
                  <code className="break-all">{cfg.config_file}</code>
                </div>
                <div>
                  <span className="font-medium text-foreground">Client secret:</span>{" "}
                  {cfg.client_secret_set ? (
                    <code>{cfg.client_secret_masked}</code>
                  ) : (
                    <span className="text-amber-600 dark:text-amber-400">belum diisi</span>
                  )}
                </div>
                <div>
                  <span className="font-medium text-foreground">API key project:</span>{" "}
                  {cfg.api_key_set ? (
                    <code>{cfg.api_key_masked}</code>
                  ) : (
                    <span className="text-amber-600 dark:text-amber-400">belum diisi</span>
                  )}
                </div>
              </div>

              {cfg.overridden_fields.length > 0 && (
                <div className="text-xs text-muted-foreground">
                  <span className="font-medium text-foreground">Field di-override:</span>{" "}
                  {cfg.overridden_fields.join(", ")}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Langkah Persiapan di Google Cloud Console</CardTitle>
          <CardDescription>
            Yang perlu disiapkan admin sebelum user bisa connect Google Drive-nya sendiri.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-xs text-muted-foreground">
          <ol className="list-decimal space-y-1.5 pl-4">
            <li>
              Buka project Google Cloud yang dipakai aplikasi ini, lalu aktifkan{" "}
              <strong>Google Drive API</strong> pada{" "}
              <em>APIs &amp; Services → Library</em>.
            </li>
            <li>
              Buat kredensial{" "}
              <strong>OAuth client ID</strong> dengan tipe{" "}
              <em>Web application</em> (
              <em>APIs &amp; Services → Credentials</em>).
            </li>
            <li>
              Tambahkan <strong>Authorized redirect URI</strong> persis sama dengan Redirect URI
              di bawah ini (untuk produksi:{" "}
              <code>https://arsippintar.sinflab.my.id/api/auth/google/callback</code>).
            </li>
            <li>
              Salin <strong>Client ID</strong> dan <strong>Client Secret</strong> ke form di bawah
              ini. API key project (opsional) hanya untuk checking konfigurasi — Google{" "}
              <strong>tidak mengizinkan</strong> menulis file ke Drive memakai API key.
            </li>
            <li>
              Di halaman <em>OAuth consent screen</em>, tambah email developer dan (untuk
              akun di luar project) publish app agar user bisa menyetujui.
            </li>
          </ol>
          <a
            href="https://console.cloud.google.com/apis/credentials"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
          >
            Buka Google Cloud Console
            <ExternalLink className="h-3 w-3" />
          </a>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Parameter OAuth</CardTitle>
          <CardDescription>
            Callback URL adalah milik <strong>backend</strong> (
            <code>/api/auth/google/callback</code>) — daftarkan URL itu di Google Cloud Console.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <Field label="Client ID">
            <Input
              value={form.client_id}
              onChange={(e) => setField("client_id", e.target.value)}
              placeholder="1234567890-abcdef.apps.googleusercontent.com"
            />
          </Field>

          <Field
            label="Client Secret"
            hint={
              cfg?.client_secret_set
                ? "Secret tersimpan. Biarkan kosong kalau tidak ingin mengubahnya."
                : "Belum ada secret tersimpan."
            }
          >
            <Input
              type="password"
              value={form.client_secret}
              onChange={(e) => setField("client_secret", e.target.value)}
              placeholder={cfg?.client_secret_set ? "•••••••• (tidak diubah)" : "client-secret"}
              autoComplete="new-password"
            />
          </Field>

          <Field
            label="Redirect URI (callback backend)"
            hint="Harus sama persis dengan yang didaftarkan di Google Cloud Console."
          >
            <Input
              value={form.redirect_uri}
              onChange={(e) => setField("redirect_uri", e.target.value)}
              placeholder="https://arsippintar.sinflab.my.id/api/auth/google/callback"
            />
          </Field>

          <Field label="Scopes" hint="Pisahkan dengan spasi.">
            <Input
              value={form.scopes}
              onChange={(e) => setField("scopes", e.target.value)}
              placeholder="https://www.googleapis.com/auth/drive.file"
            />
          </Field>

          <Field
            label="API key project (opsional)"
            hint="Hanya untuk checking konfigurasi project. Tidak dipakai untuk menulis file."
          >
            <Input
              type="password"
              value={form.api_key}
              onChange={(e) => setField("api_key", e.target.value)}
              placeholder={cfg?.api_key_set ? "•••••••• (tidak diubah)" : "AIza..."}
              autoComplete="off"
            />
          </Field>

          <Field
            label="Folder utama di Drive"
            hint="Di bawah folder ini dibuat 4 subfolder klasifikasi (KRS, KHS, Transkrip, Sertifikat)."
          >
            <Input
              value={form.root_folder}
              onChange={(e) => setField("root_folder", e.target.value)}
              placeholder="Arsip Pintar"
            />
          </Field>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Perilaku</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <ToggleRow
            checked={form.enabled}
            onChange={(v) => setField("enabled", v)}
            title="Aktifkan integrasi Google Drive"
            description="Tombol connect muncul di halaman Pengaturan user kalau konfigurasi sudah lengkap."
          />
          <ToggleRow
            checked={form.mirror_enabled}
            onChange={(v) => setField("mirror_enabled", v)}
            title="Salin dokumen otomatis ke Drive"
            description="Setiap dokumen yang diunggah ke MinIO ikut disalin ke folder Drive user tersebut. User yang belum connect dilewati."
          />
        </CardContent>
      </Card>

      <div className="flex items-center justify-between gap-3 flex-wrap border-t pt-4">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <AlertTriangle className="h-3.5 w-3.5" />
          Perubahan berlaku langsung — tanpa restart backend.
        </div>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={handleReset} disabled={resetM.isPending}>
            <RotateCcw className="mr-1.5 h-3.5 w-3.5" />
            Reset ke env
          </Button>
          <Button onClick={handleSave} disabled={updateM.isPending}>
            {updateM.isPending ? (
              <Spinner size="sm" showDots={false} className="mr-1.5" />
            ) : (
              <Save className="mr-1.5 h-3.5 w-3.5" />
            )}
            Simpan
          </Button>
        </div>
      </div>
    </div>
  )
}

function Field({
  label,
  hint,
  children,
}: {
  label: string
  hint?: string
  children: React.ReactNode
}) {
  return (
    <div className="space-y-1.5">
      <Label className="text-xs font-medium">{label}</Label>
      {children}
      {hint && <p className="text-[10px] text-muted-foreground">{hint}</p>}
    </div>
  )
}

function ToggleRow({
  checked,
  onChange,
  title,
  description,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  title: string
  description: string
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="space-y-0.5">
        <div className="flex items-center gap-1.5 text-sm font-medium">
          {checked ? (
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
          ) : (
            <KeyRound className="h-3.5 w-3.5 text-muted-foreground" />
          )}
          {title}
        </div>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
      <Switch checked={checked} onCheckedChange={onChange} />
    </div>
  )
}
