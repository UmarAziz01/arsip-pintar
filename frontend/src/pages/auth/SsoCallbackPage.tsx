import { useEffect, useRef, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { AlertCircle, Loader2 } from "lucide-react"

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { useSsoExchange } from "@/api/hooks"

/**
 * Halaman callback SSO.
 *
 * Backend me-redirect browser ke sini dengan `?code=<kode sekali-pakai>`.
 * Kode itu langsung ditukar jadi token JWT lewat POST /auth/sso/exchange —
 * token tidak pernah muncul di URL.
 */
export default function SsoCallbackPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const exchange = useSsoExchange()
  const [error, setError] = useState<string | null>(null)
  const started = useRef(false)

  const code = searchParams.get("code")

  useEffect(() => {
    // StrictMode bisa menjalankan effect dua kali — kode hanya bisa dipakai
    // sekali, jadi jangan tukar ulang.
    if (started.current) return
    started.current = true

    if (!code) {
      setError("Kode login SSO tidak ditemukan. Silakan coba login kembali.")
      return
    }

    exchange
      .mutateAsync(code)
      .then(() => navigate("/dokumen", { replace: true }))
      .catch((err: unknown) => {
        const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        setError(detail ?? "Login SSO gagal. Silakan coba lagi.")
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code])

  return (
    <div className="flex min-h-screen items-center justify-center bg-muted/20 p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <CardTitle className="text-xl">Login SSO</CardTitle>
          <CardDescription>
            {error ? "Autentikasi tidak berhasil" : "Menyelesaikan autentikasi..."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-center">
          {error ? (
            <>
              <AlertCircle className="mx-auto h-10 w-10 text-destructive" />
              <p className="text-sm text-muted-foreground">{error}</p>
              <Button className="w-full" onClick={() => navigate("/login", { replace: true })}>
                Kembali ke halaman login
              </Button>
            </>
          ) : (
            <>
              <Loader2 className="mx-auto h-10 w-10 animate-spin text-primary" />
              <p className="text-sm text-muted-foreground">
                Mohon tunggu sebentar, Anda sedang diarahkan ke dashboard...
              </p>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
