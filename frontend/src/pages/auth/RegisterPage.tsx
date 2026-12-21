import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import { zodResolver } from "@hookform/resolvers/zod"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { AxiosError } from "axios"
import { LogIn } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Spinner } from "@/components/Spinner"
import { PasswordInput } from "@/components/auth/PasswordInput"
import { useRegister, useSsoStatus } from "@/api/hooks"
import { useAuthLayoutMeta } from "@/components/layouts/AuthLayoutContext"
import { buildSsoStartUrl } from "@/lib/sso"

const registerSchema = z.object({
  nama: z.string().min(2, "Nama minimal 2 karakter").max(150, "Maksimal 150 karakter"),
  email: z.string().email("Format email tidak valid"),
  password: z.string().min(8, "Password minimal 8 karakter"),
  passwordConfirm: z.string().min(8, "Password minimal 8 karakter"),
}).refine((d) => d.password === d.passwordConfirm, {
  message: "Konfirmasi password tidak cocok",
  path: ["passwordConfirm"],
})

type RegisterFormValues = z.infer<typeof registerSchema>

export default function RegisterPage() {
  useAuthLayoutMeta("Daftar", "Buat akun Arsip Pintar untuk mulai mengelola dokumen akademik.")

  const navigate = useNavigate()
  const registerMut = useRegister()
  const [serverError, setServerError] = useState<string | null>(null)

  // Status SSO — menentukan apakah tombol SSO ditampilkan.
  const ssoQ = useSsoStatus()
  const ssoReady = Boolean(ssoQ.data?.enabled && ssoQ.data?.ready)

  // Backend mengarahkan balik ke sini dengan pesan error kalau alur SSO
  // gagal (domain ditolak, provider menolak, dll).
  const [searchParams] = useSearchParams()
  const ssoError = searchParams.get("sso_error")
  const displayedError = ssoError ?? serverError

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<RegisterFormValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: { nama: "", email: "", password: "", passwordConfirm: "" },
  })

  const handleRegister = async (data: RegisterFormValues) => {
    setServerError(null)
    try {
      await registerMut.mutateAsync({
        nama: data.nama,
        email: data.email,
        password: data.password,
      })
      
      // Redirect ke halaman aktivasi dengan email terisi di URL query
      navigate(`/activate?email=${encodeURIComponent(data.email.trim())}`, { replace: true })
    } catch (err) {
      if (err instanceof AxiosError) {
        const body = err.response?.data as { detail?: string; message?: string } | undefined
        setServerError(body?.detail ?? body?.message ?? "Registrasi gagal, coba lagi.")
      } else {
        setServerError("Registrasi gagal, coba lagi.")
      }
    }
  }

  const isLoading = registerMut.isPending

  return (
    <>
      <form onSubmit={handleSubmit(handleRegister)} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="nama">Nama Lengkap</Label>
          <Input
            id="nama"
            type="text"
            placeholder="Umar Abdul Aziz"
            autoComplete="name"
            className={errors.nama ? "border-red-500 focus-visible:ring-red-500/30" : ""}
            {...register("nama")}
          />
          {errors.nama && (
            <p className="text-xs text-red-500">{errors.nama.message}</p>
          )}
        </div>

        <div className="space-y-2">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            type="email"
            placeholder="nama@uin.ac.id"
            autoComplete="email"
            className={errors.email ? "border-red-500 focus-visible:ring-red-500/30" : ""}
            {...register("email")}
          />
          {errors.email && (
            <p className="text-xs text-red-500">{errors.email.message}</p>
          )}
        </div>

        <div className="space-y-2">
          <Label htmlFor="password">Password</Label>
          <PasswordInput
            id="password"
            placeholder="min. 8 karakter"
            autoComplete="new-password"
            className={errors.password ? "border-red-500 focus-visible:ring-red-500/30" : ""}
            {...register("password")}
          />
          {errors.password && (
            <p className="text-xs text-red-500">{errors.password.message}</p>
          )}
        </div>

        <div className="space-y-2">
          <Label htmlFor="passwordConfirm">Konfirmasi Password</Label>
          <PasswordInput
            id="passwordConfirm"
            placeholder="ulangi password"
            autoComplete="new-password"
            className={
              errors.passwordConfirm ? "border-red-500 focus-visible:ring-red-500/30" : ""
            }
            {...register("passwordConfirm")}
          />
          {errors.passwordConfirm && (
            <p className="text-xs text-red-500">{errors.passwordConfirm.message}</p>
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
              Mendaftar...
            </span>
          ) : (
            "Daftar"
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
        Sudah punya akun?{" "}
        <Link to="/login" className="text-blue-600 hover:underline">
          Masuk
        </Link>
      </p>
    </>
  )
}
