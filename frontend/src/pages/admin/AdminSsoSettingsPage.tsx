import { useEffect, useState } from "react"
import {
  KeyRound,
  ShieldCheck,
  RotateCcw,
  Save,
  AlertTriangle,
  CheckCircle2,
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
  useAdminSsoConfig,
  useResetAdminSsoConfig,
  useUpdateAdminSsoConfig,
} from "@/api/hooks"
import type { SsoConfigUpdate } from "@/api/endpoints/api.service"

interface FormState {
  enabled: boolean
  client_id: string
  client_secret: string
  authorize_url: string
  token_url: string
  userinfo_url: string
  redirect_uri: string
  scopes: string
  allowed_domains: string
  button_label: string
  auto_register: boolean
}

const EMPTY_FORM: FormState = {
  enabled: false,
  client_id: "",
  client_secret: "",
  authorize_url: "",
  token_url: "",
  userinfo_url: "",
  redirect_uri: "",
  scopes: "openid email profile",
  allowed_domains: "",
  button_label: "Login dengan SSO",
  auto_register: true,
}

export default function AdminSsoSettingsPage() {
  const configQ = useAdminSsoConfig()
  const updateM = useUpdateAdminSsoConfig()
  const resetM = useResetAdminSsoConfig()

  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const [loaded, setLoaded] = useState(false)
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null)

  // Isi form dari config server sekali config tersedia.
  useEffect(() => {
    if (!configQ.data || loaded) return
    const c = configQ.data
    setForm({
      enabled: c.enabled,
      client_id: c.client_id,
      // Secret tidak pernah dikirim balik ke FE — field dibiarkan kosong.
      client_secret: "",
      authorize_url: c.authorize_url,
      token_url: c.token_url,
      userinfo_url: c.userinfo_url,
      redirect_uri: c.redirect_uri,
      scopes: c.scopes,
      allowed_domains: c.allowed_domains.join(", "),
      button_label: c.button_label,
      auto_register: c.auto_register,
    })
    setLoaded(true)
  }, [configQ.data, loaded])

  const setField = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }))

  const handleSave = () => {
    setBanner(null)
    const payload: SsoConfigUpdate = {
      enabled: form.enabled,
      client_id: form.client_id.trim(),
      authorize_url: form.authorize_url.trim(),
      token_url: form.token_url.trim(),
      userinfo_url: form.userinfo_url.trim(),
      redirect_uri: form.redirect_uri.trim(),
      scopes: form.scopes.trim(),
      allowed_domains: form.allowed_domains
        .split(",")
        .map((d) => d.trim().toLowerCase().replace(/^@/, ""))
        .filter(Boolean),
      button_label: form.button_label.trim(),
      auto_register: form.auto_register,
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
            ? "Konfigurasi SSO disimpan. Tombol SSO sudah aktif di halaman login."
            : "Konfigurasi disimpan, tapi belum lengkap — lengkapi field yang masih kosong.",
        })
        setField("client_secret", "")
        configQ.refetch()
      },
      onError: (err) => {
        const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        setBanner({ kind: "err", text: detail ?? "Gagal menyimpan konfigurasi SSO." })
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
        setBanner({ kind: "err", text: "Gagal menghapus override konfigurasi SSO." }),
    })
  }

  const cfg = configQ.data

  return (
    <div className="p-6 space-y-6">
      <PageHeader
        title="SSO Settings"
        description="Konfigurasi login SSO (OIDC Authorization Code + PKCE). Nilai di sini menimpa environment variable."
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
          <CardTitle>Parameter Provider</CardTitle>
          <CardDescription>
            Callback URL adalah milik <strong>backend</strong> (
            <code>/api/auth/sso/callback</code>) — daftarkan URL itu di provider SSO.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <Field label="Client ID">
            <Input
              value={form.client_id}
              onChange={(e) => setField("client_id", e.target.value)}
              placeholder="client-id-provider"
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

          <Field label="Authorize URL">
            <Input
              value={form.authorize_url}
              onChange={(e) => setField("authorize_url", e.target.value)}
              placeholder="https://provider.example.com/authorize"
            />
          </Field>

          <Field label="Token URL">
            <Input
              value={form.token_url}
              onChange={(e) => setField("token_url", e.target.value)}
              placeholder="https://provider.example.com/token"
            />
          </Field>

          <Field label="Userinfo URL">
            <Input
              value={form.userinfo_url}
              onChange={(e) => setField("userinfo_url", e.target.value)}
              placeholder="https://provider.example.com/userinfo"
            />
          </Field>

          <Field
            label="Redirect URI (callback backend)"
            hint="Harus sama persis dengan yang didaftarkan di provider SSO."
          >
            <Input
              value={form.redirect_uri}
              onChange={(e) => setField("redirect_uri", e.target.value)}
              placeholder="https://arsippintar.sinflab.my.id/api/auth/sso/callback"
            />
          </Field>

          <Field label="Scopes" hint="Pisahkan dengan spasi.">
            <Input
              value={form.scopes}
              onChange={(e) => setField("scopes", e.target.value)}
              placeholder="openid email profile"
            />
          </Field>

          <Field
            label="Domain yang diizinkan"
            hint="Kosongkan untuk menerima semua domain. Pisahkan dengan koma."
          >
            <Input
              value={form.allowed_domains}
              onChange={(e) => setField("allowed_domains", e.target.value)}
              placeholder="uin.ac.id, student.university.ac.id"
            />
          </Field>

          <Field label="Label tombol di halaman login">
            <Input
              value={form.button_label}
              onChange={(e) => setField("button_label", e.target.value)}
              placeholder="Login dengan SSO"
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
            title="Aktifkan SSO"
            description="Tombol SSO muncul di halaman login kalau konfigurasi sudah lengkap."
          />
          <ToggleRow
            checked={form.auto_register}
            onChange={(v) => setField("auto_register", v)}
            title="Auto-register user baru"
            description="User yang login pertama kali lewat SSO dibuat otomatis dengan kuota default. Password-nya acak dan hanya bisa diatur lewat panel User Management. Kalau dimatikan, email yang belum punya akun lokal akan ditolak."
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
