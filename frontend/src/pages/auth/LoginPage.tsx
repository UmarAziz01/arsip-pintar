import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import { zodResolver } from "@hookform/resolvers/zod"
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom"
import { LogIn } from "lucide-react"

import { AxiosError } from "axios"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Spinner } from "@/components/Spinner"
import { useLogin, useMe, useSsoStatus } from "@/api/hooks"
import { useAuthStore } from "@/stores/useAuthStore"
import { useAuthLayoutMeta } from "@/components/layouts/AuthLayoutContext"
import { PasswordInput } from "@/components/auth/PasswordInput"
import { buildSsoStartUrl } from "@/lib/sso"

const loginSchema = z.object({
  email: z.string().email("Format email tidak valid"),
  password: z.string().min(1, "Password tidak boleh kosong"),
})

export default function LoginPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { setCurrentUser, user: storedUser } = useAuthStore()
  const login = useLogin()
  // Probe sesi aktif via /auth/me. Kalau backend bilang user valid dan
  // kita TIDAK sedang dalam mode addAccount, langsung tendang ke
  // /dokumen — tidak perlu form login lagi.
  const skipMe = !storedUser
  const meQ = useMe({ skip: skipMe })
  // Status SSO — menentukan apakah tombol SSO ditampilkan.
  const ssoQ = useSsoStatus()
  const ssoReady = Boolean(ssoQ.data?.enabled && ssoQ.data?.ready)

  // Backend mengarahkan balik ke sini dengan pesan error kalau alur SSO
  // gagal (domain ditolak, provider menolak, dll).
  const [serverError, setServerError] = useState<string | null>(null)
  const ssoError = searchParams.get("sso_error")
  const displayedError = ssoError ?? serverError

  const layoutTitle = "Masuk"
  const layoutDescription = skipMe
    ? "Masukkan akun Anda untuk melanjutkan."
    : meQ.isLoading
      ? "Memeriksa sesi..."
      : "Masukkan akun Anda untuk melanjutkan."
  useAuthLayoutMeta(layoutTitle, layoutDescription)

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<z.infer<typeof loginSchema>>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  })

  const onSubmit = async (data: z.infer<typeof loginSchema>) => {
    setServerError(null)
    try {
      const res = await login.mutateAsync({ email: data.email, password: data.password })
      setCurrentUser(res.user)
      navigate("/dokumen", { replace: true })
    } catch (err) {
      if (err instanceof AxiosError) {
        const body = err.response?.data as { detail?: string; message?: string } | undefined
        setServerError(body?.detail ?? body?.message ?? "Login gagal, coba lagi.")
      } else {
        setServerError("Login gagal, coba lagi.")
      }
    }
  }

  const isLoading = login.isPending

  const loginForm = (
    <>
      <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            type="email"
            placeholder="nama@uin.ac.id"
            autoComplete="email"
            {...register("email")}
          />
          {errors.email && <p className="text-xs text-red-500">{errors.email.message}</p>}
        </div>
        <div className="space-y-2">
          <Label htmlFor="password">Password</Label>
          <PasswordInput
            id="password"
            placeholder="••••••••"
            autoComplete="current-password"
            className={errors.password ? "border-red-500 focus-visible:ring-red-500/30" : ""}
            {...register("password")}
          />
          {errors.password && (
            <p className="text-xs text-red-500">{errors.password.message}</p>
          )}
        </div>

        {displayedError && (
          <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900/40 dark:bg-red-950/30 dark:text-red-300">
            {displayedError}
          </div>
        )}

        <Button type="submit" className="w-full" disabled={isLoading}>
          {isLoading ? (
            <span className="inline-flex items-center gap-2">
              <Spinner size="sm" showDots={false} />
              Memproses...
            </span>
          ) : (
            "Masuk"
          )}
        </Button>
      </form>

      {ssoReady && (
        <>
          <div className="my-4 flex items-center gap-3">
            <Separator className="flex-1" />
            <span className="text-xs uppercase tracking-wider text-muted-foreground">atau</span>
            <Separator className="flex-1" />
          </div>

          <Button
            type="button"
            variant="outline"
            className="w-full"
            onClick={() => {
              window.location.href = buildSsoStartUrl()
            }}
          >
            <LogIn className="mr-2 h-4 w-4" />
            {ssoQ.data?.button_label || "Login dengan SSO"}
          </Button>
        </>
      )}

      <p className="mt-4 text-center text-sm text-muted-foreground">
        Belum punya akun?{" "}
        <Link to="/register" className="font-medium text-blue-600 hover:underline">
          Daftar
        </Link>
      </p>
    </>
  )

  if (skipMe) {
    return loginForm
  }

  if (meQ.isLoading) {
    return (
      <div className="flex justify-center py-4">
        <Spinner size="md" label="Memeriksa sesi..." />
      </div>
    )
  }

  if (meQ.data?.user) {
    return <Navigate to="/dokumen" replace />
  }

  return loginForm
}
