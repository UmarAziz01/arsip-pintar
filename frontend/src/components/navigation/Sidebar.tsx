import { useEffect, useRef, useState, type ComponentType } from "react"
import { Link, useLocation, useNavigate } from "react-router-dom"
import {
  LayoutDashboard,
  FileText,
  FilePlus2,
  KeyRound,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  UserCircle,
  ShieldCheck,
  HardDrive,
  Users,
  Brain,
  ShieldQuestion,
  Cloud,
} from "lucide-react"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ModeToggle } from "@/components/mode-toggle"
import { LanguageToggle } from "@/components/language-toggle"
import { Settings } from "lucide-react"
import { Spinner } from "@/components/Spinner"
import { useAuthStore } from "@/stores/useAuthStore"
import { useLogout } from "@/api/hooks"
import { isAdminUser } from "@/lib/auth"
import { markExplicitLogout } from "@/api/client"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"

const SIDEBAR_WIDTH_KEY = "sidebar-width"
const SIDEBAR_COLLAPSED_KEY = "sidebar-collapsed"

const MIN_WIDTH = 240
const MAX_WIDTH = 420
const DEFAULT_WIDTH = 260

function initialsFromName(name: string): string {
  return (
    name
      ?.split(" ")
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase() ?? "")
      .join("") || "?"
  )
}

const NAV_ITEMS = [
  { type: "link" as const, label: "Beranda", path: "/beranda", icon: LayoutDashboard },
  { type: "link" as const, label: "Dokumen", path: "/dokumen", icon: FileText },
  { type: "link" as const, label: "Unggah", path: "/unggah", icon: FilePlus2 },
  // { type: "link" as const, label: "Pencarian", path: "/search", icon: Search },
  { type: "link" as const, label: "Profil", path: "/profil", icon: UserCircle },
  { type: "link" as const, label: "Kunci API", path: "/kunci", icon: KeyRound },
]

const ADMIN_NAV_ITEMS = [
  { type: "link" as const, label: "Storage Monitor", path: "/admin/storage", icon: HardDrive },
  { type: "link" as const, label: "User Management", path: "/admin/users", icon: Users },
  { type: "link" as const, label: "API Key (admin)", path: "/admin/api-keys", icon: KeyRound },
  { type: "link" as const, label: "Model Upload", path: "/admin/models", icon: Brain },
  { type: "link" as const, label: "SSO Settings", path: "/admin/sso", icon: ShieldQuestion },
  { type: "link" as const, label: "Google Drive", path: "/admin/gdrive", icon: Cloud },
]

type AdminNavLink = (typeof ADMIN_NAV_ITEMS)[number]

export default function Sidebar() {
  const location = useLocation()
  const navigate = useNavigate()
  const { user, clear } = useAuthStore()
  const logoutMutation = useLogout()

  const [isCollapsed, setIsCollapsed] = useState(
    () => localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true",
  )
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    const saved = localStorage.getItem(SIDEBAR_WIDTH_KEY)
    return saved ? parseInt(saved, 10) : DEFAULT_WIDTH
  })
  const [isResizing, setIsResizing] = useState(false)
  const [searchQuery] = useState("")
  const [showLogoutDialog, setShowLogoutDialog] = useState(false)
  const sidebarRef = useRef<HTMLElement>(null)


  const isActive = (path: string) =>
    path === "/beranda" ? location.pathname === "/" || location.pathname === path : location.pathname === path || location.pathname.startsWith(path + "/")

  useEffect(() => {
    if (user) {
      // nothing — placeholder for cross-tab sync
    }
  }, [user?.id])

  const handleLogout = () => {
    markExplicitLogout()
    clear()
    navigate("/login", { replace: true })
    logoutMutation.mutate()
  }

  const filteredNavItems = searchQuery.trim()
    ? NAV_ITEMS.filter((n) => n.label.toLowerCase().includes(searchQuery.toLowerCase()))
    : NAV_ITEMS

  const filteredAdminItems = searchQuery.trim()
    ? ADMIN_NAV_ITEMS.filter((n) => n.label.toLowerCase().includes(searchQuery.toLowerCase()))
    : ADMIN_NAV_ITEMS

  const showAdminMenu = isAdminUser(user)

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      if (!isResizing) return
      const newWidth = e.clientX
      if (newWidth >= MIN_WIDTH && newWidth <= MAX_WIDTH) {
        setSidebarWidth(newWidth)
        localStorage.setItem(SIDEBAR_WIDTH_KEY, newWidth.toString())
      }
    }
    const handleMouseUp = () => setIsResizing(false)
    if (isResizing) {
      document.addEventListener("mousemove", handleMouseMove)
      document.addEventListener("mouseup", handleMouseUp)
      document.body.style.cursor = "col-resize"
      document.body.style.userSelect = "none"
    }
    return () => {
      document.removeEventListener("mousemove", handleMouseMove)
      document.removeEventListener("mouseup", handleMouseUp)
      document.body.style.cursor = "default"
      document.body.style.userSelect = "auto"
    }
  }, [isResizing])

  useEffect(() => {
    localStorage.setItem(SIDEBAR_COLLAPSED_KEY, isCollapsed.toString())
  }, [isCollapsed])

  useEffect(() => {
    const handleSidebarEvent = (e: Event) => {
      const detail = (e as CustomEvent<{ collapsed?: boolean }>).detail
      if (detail && typeof detail.collapsed === "boolean") {
        setIsCollapsed(detail.collapsed)
      } else {
        const savedState = localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true"
        setIsCollapsed(savedState)
      }
    }
    window.addEventListener("sidebar-toggle", handleSidebarEvent as EventListener)
    return () => window.removeEventListener("sidebar-toggle", handleSidebarEvent as EventListener)
  }, [])

  return (
    <>
      <aside
        ref={sidebarRef}
        className={`border-r bg-white dark:bg-zinc-950 flex flex-col justify-between h-screen sticky top-0 transition-[width] duration-200 ease-out z-20 select-none ${
          isCollapsed ? "w-16" : ""
        }`}
        style={{ width: isCollapsed ? "68px" : `${sidebarWidth}px` }}
      >
        <div className="h-14 border-b flex items-center justify-between px-3 gap-2 shrink-0">
          {!isCollapsed ? (
            <>
              <Link
                to="/beranda"
                className="flex items-center gap-2.5 min-w-0 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring"
                title="Arsip Pintar"
              >
                <img
                  src="/favicon.svg"
                  alt="Arsip Pintar"
                  width={28}
                  height={28}
                  className="h-7 w-7 shrink-0"
                />
                <span className="font-bold text-sm tracking-tight truncate">
                  Arsip Pintar
                </span>
              </Link>
              <button
                type="button"
                className="h-8 w-8 flex items-center justify-center rounded-md hover:bg-zinc-100 dark:hover:bg-zinc-800 text-muted-foreground transition-colors shrink-0"
                onClick={() => setIsCollapsed(true)}
                title="Tutup sidebar"
              >
                <PanelLeftClose className="h-4 w-4" />
              </button>
            </>
          ) : (
            <div className="w-full flex justify-center items-center">
              <button
                type="button"
                className="group relative h-9 w-9 flex items-center justify-center rounded-md hover:bg-zinc-100 dark:hover:bg-zinc-800 transition-colors"
                onClick={() => setIsCollapsed(false)}
                title="Buka sidebar"
              >
                <img
                  src="/favicon.svg"
                  alt="Arsip Pintar"
                  width={24}
                  height={24}
                  className="h-6 w-6 shrink-0"
                />
                <PanelLeftOpen className="h-4 w-4 absolute text-primary opacity-0 transition-opacity duration-150 group-hover:opacity-100" />
              </button>
            </div>
          )}
        </div>

        {/* <div className="p-2 border-b border-zinc-100 dark:border-zinc-800/60 shrink-0">
          {!isCollapsed ? (
            <div className="relative flex items-center">
              <SearchIcon className="absolute left-2.5 h-3.5 w-3.5 text-muted-foreground pointer-events-none" />
              <input
                ref={searchInputRef}
                type="text"
                placeholder="Cari menu..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full h-8 pl-8 pr-7 text-xs rounded-md bg-zinc-100/80 dark:bg-zinc-900 border border-transparent focus:border-primary/40 focus:bg-background focus:outline-none transition-all placeholder:text-muted-foreground/70"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery("")}
                  className="absolute right-2 text-muted-foreground hover:text-foreground"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          ) : (
            <div className="flex justify-center">
              <button
                type="button"
                onClick={() => {
                  setIsCollapsed(false)
                  setTimeout(() => searchInputRef.current?.focus(), 150)
                }}
                className="h-8 w-8 flex items-center justify-center rounded-md hover:bg-zinc-100 dark:hover:bg-zinc-800 text-muted-foreground transition-colors"
                title="Cari"
              >
                <SearchIcon className="h-4 w-4" />
              </button>
            </div>
          )}
        </div> */}

        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {!isCollapsed && (
            <p className="px-2.5 py-1 text-[10px] font-semibold text-muted-foreground uppercase tracking-wider">
              Menu
            </p>
          )}
          {filteredNavItems.map((entry) => (
            <SidebarLink key={entry.path} entry={entry} isActive={isActive} isCollapsed={isCollapsed} />
          ))}
          {searchQuery && filteredNavItems.length === 0 && (
            <p className="px-2.5 py-1 text-xs text-muted-foreground">Tidak ada menu.</p>
          )}

          {showAdminMenu && (
            <>
              <div className="h-px bg-zinc-200 dark:bg-zinc-800 my-2 mx-2" />
              {!isCollapsed && (
                <p className="px-2.5 py-1 text-[10px] font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-1.5">
                  <ShieldCheck className="h-3 w-3" />
                  Admin
                </p>
              )}
              {filteredAdminItems.map((entry) => (
                <SidebarLink
                  key={entry.path}
                  entry={entry as AdminNavLink}
                  isActive={isActive}
                  isCollapsed={isCollapsed}
                />
              ))}
            </>
          )}
        </div>

        <div className="p-2 border-t bg-zinc-50/75 dark:bg-zinc-900/50 space-y-1.5 shrink-0 flex flex-col">
          {!isCollapsed ? (
            <div className="flex flex-col gap-1 justify-center">
              {<LanguageToggle isCollapsed={isCollapsed} />}
              {<ModeToggle isCollapsed={isCollapsed} />}
              {<Link
                to="/settings"
                className="h-9 w-full flex items-center gap-2.5 px-2.5 rounded-lg text-xs font-medium text-zinc-700 dark:text-zinc-300 border border-transparent hover:border-zinc-200 dark:hover:border-zinc-800 hover:bg-zinc-100 dark:hover:bg-zinc-800/80 transition-colors"
                title="Pengaturan Tampilan"
                aria-label="Pengaturan Tampilan"
              >
                <Settings className="h-4 w-4 shrink-0 text-zinc-500 dark:text-zinc-400" />
                <span className="truncate flex-1 text-left">Pengaturan</span>
              </Link>}
            </div>
          ) : (
            <div className="flex flex-col gap-1.5">
              {/* <LanguageToggle isCollapsed={isCollapsed} />
              <ModeToggle isCollapsed={isCollapsed} />
              <Link
                to="/settings"
                className="h-9 w-full flex items-center justify-center rounded-lg text-zinc-700 dark:text-zinc-300 border border-transparent hover:border-zinc-200 dark:hover:border-zinc-800 hover:bg-zinc-100 dark:hover:bg-zinc-800/80 transition-colors"
                title="Pengaturan"
                aria-label="Pengaturan"
              > */}
                {/* <Settings className="h-4 w-4 text-zinc-500 dark:text-zinc-400" /> */}
              {/* </Link> */}
            </div>
          )}

          <DropdownMenu>
            <DropdownMenuTrigger
              className={`w-full h-12 flex items-center rounded-lg ${
                isCollapsed ? "justify-center px-0" : "justify-between px-2"
              } hover:bg-white dark:hover:bg-zinc-800 border border-transparent hover:border-zinc-200 dark:hover:border-zinc-700 transition-colors`}
              title={isCollapsed ? user?.nama : undefined}
            >
              <div className="flex items-center gap-2 min-w-0">
                <Avatar className="h-7 w-7 shrink-0">
                  <AvatarFallback className="bg-primary text-primary-foreground text-xs font-semibold">
                    {initialsFromName(user?.nama ?? "?")}
                  </AvatarFallback>
                </Avatar>
                {!isCollapsed && (
                  <div className="flex flex-col text-left truncate leading-tight">
                    <span className="text-xs font-semibold truncate">{user?.nama ?? "Pengguna"}</span>
                    <span className="text-[10px] text-muted-foreground truncate">{user?.email}</span>
                  </div>
                )}
              </div>
            </DropdownMenuTrigger>
            <DropdownMenuContent side="right" align="end" className="w-56">
              <DropdownMenuGroup>
                <DropdownMenuLabel className="text-xs">{user?.email}</DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  onClick={() => navigate("/profil")}
                  className="cursor-pointer text-xs"
                >
                  <UserCircle className="mr-2 h-4 w-4" /> Profil
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={() => navigate("/kunci")}
                  className="cursor-pointer text-xs"
                >
                  <KeyRound className="mr-2 h-4 w-4" /> Kunci API
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>

          <button
            type="button"
            onClick={() => setShowLogoutDialog(true)}
            disabled={logoutMutation.isPending}
            className={`w-full h-8 flex items-center rounded-md text-xs font-medium text-red-600 hover:text-red-700 hover:bg-red-50 dark:hover:bg-red-950/40 border border-red-200/60 dark:border-red-900/40 transition-colors disabled:opacity-60 disabled:cursor-not-allowed ${
              isCollapsed ? "justify-center px-0" : "justify-start px-2.5 gap-2"
            }`}
            title={isCollapsed ? "Logout" : undefined}
          >
            {logoutMutation.isPending ? (
              <Spinner size="sm" showDots={false} />
            ) : (
              <LogOut className="h-3.5 w-3.5 shrink-0" />
            )}
            {!isCollapsed && (
              <span>{logoutMutation.isPending ? "Memproses..." : "Logout"}</span>
            )}
          </button>
        </div>
      </aside>

      <div
        className="w-1 bg-transparent hover:bg-primary/20 cursor-col-resize active:bg-primary/40 transition-colors z-20"
        onMouseDown={() => setIsResizing(true)}
      />

      <Dialog open={showLogoutDialog} onOpenChange={setShowLogoutDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Logout</DialogTitle>
            <DialogDescription>
              Anda akan keluar dari sesi aktif. Token JWT akan dihapus dari browser.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setShowLogoutDialog(false)}>
              Batal
            </Button>
            <Button
              className="bg-red-600 hover:bg-red-700 text-white"
              onClick={handleLogout}
            >
              Ya, Logout
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function SidebarLink({
  entry,
  isActive,
  isCollapsed,
}: {
  entry: { label: string; path: string; icon: ComponentType<{ className?: string }> }
  isActive: (path: string) => boolean
  isCollapsed: boolean
}) {
  const Icon = entry.icon
  const active = isActive(entry.path)
  return (
    <Link
      to={entry.path}
      className={`w-full h-9 flex items-center rounded-md text-sm font-medium transition-all ${
        active
          ? "bg-primary/10 text-primary font-semibold border-l-2 border-primary"
          : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-50"
      } ${isCollapsed ? "justify-center px-0" : "justify-start px-2.5 gap-2.5"}`}
      title={isCollapsed ? entry.label : undefined}
    >
      <Icon className="h-4 w-4 shrink-0" />
      {!isCollapsed && <span className="truncate">{entry.label}</span>}
    </Link>
  )
}
