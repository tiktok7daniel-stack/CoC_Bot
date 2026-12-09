import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType, type LazyExoticComponent } from "react"
import type { PageKey, PageProps } from "@/lib/nav"
import { MotionConfig, motion } from "motion/react"
import {
  Bot, Cpu, Download, FlaskConical, History, Layers, LayoutDashboard, Moon, Play, Radar, Search, SlidersHorizontal, Sparkles,
  Sun,
} from "lucide-react"
import { CrownlabMark } from "@/components/cf/brand"
import { Toaster } from "@/components/ui/sonner"
import { toast } from "sonner"
import { usePlayLanguage } from "@/lib/play-language"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Button } from "@/components/ui/button"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader,
  SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger, useSidebar,
} from "@/components/ui/sidebar"
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { Dot, type Tone } from "@/components/cf/kit"
import { TitleBar } from "@/components/cf/titlebar"
import { AppStateProvider, useApp } from "@/lib/app-state"
import { call, init } from "@/lib/bridge"
import { Loading } from "@/components/cf/kit"

/** Page code, loaded on first use and prefetched when the window is idle after the first paint. */
const load: Record<PageKey, () => Promise<{ default: ComponentType<PageProps> }>> = {
  dashboard: () => import("@/pages/dashboard"),
  play: () => import("@/pages/play"),
  live: () => import("@/pages/live"),
  decks: () => import("@/pages/decks"),
  cards: () => import("@/pages/cards"),
  models: () => import("@/pages/models"),
  firstlight: () => import("@/pages/firstlight"),
  crforge: () => import("@/pages/crforge"),
  history: () => import("@/pages/records"),
  matches: () => import("@/pages/matches"),
  setup: () => import("@/pages/setup"),
  device: () => import("@/pages/device"),
  settings: () => import("@/pages/settings"),
}
const pages = Object.fromEntries(Object.entries(load).map(([k, f]) => [k, lazy(f)])) as Record<PageKey, LazyExoticComponent<ComponentType<PageProps>>>
/** Pages whose code is here already: rendered directly, so React does not suspend (its fallback throttle is 300 ms). */
const ready: Partial<Record<PageKey, ComponentType<PageProps>>> = {}
for (const [k, f] of Object.entries(load) as [PageKey, (typeof load)[PageKey]][]) load[k] = () => f().then((m) => { ready[k] = m.default; return m })
export type { PageKey }

type NavItem = { key: PageKey; name: string; icon: ComponentType<{ className?: string }> }
/** The four things a player does, in order; then the lab (engines, models, analysis). */
export const MAIN: NavItem[] = [
  { key: "play", name: "Play", icon: Play },
  { key: "decks", name: "Decks", icon: Layers },
  { key: "matches", name: "Match history", icon: History },
  { key: "setup", name: "Setup & settings", icon: SlidersHorizontal },
]
export const NAV: { group: string; items: NavItem[] }[] = [
  { group: "Lab", items: [
    { key: "dashboard", name: "Overview", icon: LayoutDashboard },
    { key: "live", name: "Live view", icon: Radar },
    { key: "models", name: "AI models", icon: Bot },
    { key: "firstlight", name: "FirstLight", icon: Sparkles },
    { key: "crforge", name: "CRForge", icon: Cpu },
    { key: "history", name: "Replay analysis", icon: FlaskConical },
  ] },
]
/** Pages reached from Setup & settings (their own addresses still work). */
const INNER: NavItem[] = [
  { key: "device", name: "Device", icon: SlidersHorizontal },
  { key: "settings", name: "Settings", icon: SlidersHorizontal },
]
const SYSTEM: NavItem[] = []
const ALL = [...MAIN, ...NAV.flatMap((g) => g.items), ...INNER]
const SECTION: Partial<Record<PageKey, PageKey>> = { device: "setup", settings: "setup" }

/** Old addresses of pages that moved (Crownlab 8.0) still lead somewhere. */
const MOVED: Record<string, PageKey> = { training: "firstlight", simulation: "crforge", replays: "history", knowledge: "history", performance: "history" }
function readPage(): PageKey {
  const h = window.location.hash.replace(/^#\/?/, "")
  if (h in pages) return h as PageKey
  return MOVED[h] ?? "play"
}

function initialTheme(): "light" | "dark" {
  const q = new URLSearchParams(window.location.search).get("theme")
  const saved = localStorage.getItem("cf-theme")
  return (saved ?? q) === "dark" ? "dark" : "light"
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <TooltipProvider delayDuration={250}>
        <AppStateProvider>
          <Shell />
          <Toaster position="bottom-right" />
        </AppStateProvider>
      </TooltipProvider>
    </MotionConfig>
  )
}

let lastNotice = 0

function Shell() {
  const [page, setPage] = useState<PageKey>(readPage)
  const [theme, setTheme] = useState(initialTheme)
  const [version, setVersion] = useState("")
  const [palette, setPalette] = useState(false)
  const { state, app } = useApp()
  const { rtl } = usePlayLanguage()
  useEffect(() => {
    document.documentElement.lang = rtl ? "ar" : "en"
  }, [rtl])
  useEffect(() => {
    for (const notice of state?.notices ?? []) {
      if (notice.id <= lastNotice) continue
      lastNotice = notice.id
      const show = notice.kind === "bad" ? toast.error : notice.kind === "warn" ? toast.warning : toast.message
      const text = rtl && notice.text === "Save failed" ? "الحفظ فشل" : notice.text
      show(text, notice.persistent ? { duration: Infinity, closeButton: true } : undefined)
    }
  }, [state?.notices, rtl])

  useEffect(() => { document.documentElement.classList.toggle("dark", theme === "dark") }, [theme])
  useEffect(() => {
    init().then((i) => setVersion(i.version)).catch(() => setVersion(""))
    call("page_ready").catch(() => {})

  }, [])
  useEffect(() => {
    const onHash = () => setPage(readPage())
    window.addEventListener("hashchange", onHash)
    return () => window.removeEventListener("hashchange", onHash)
  }, [])
  const go = useCallback((p: PageKey) => {
    if (window.location.hash !== `#/${p}`) window.location.hash = `/${p}`
    setPage(p)
  }, [])
  useEffect(() => { window.cfGo = (p: string) => go((p in pages ? p : MOVED[p] ?? "dashboard") as PageKey) }, [go])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v) }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "t") { e.preventDefault(); toggleTheme() }
      if ((e.ctrlKey || e.metaKey) && /^[1-9]$/.test(e.key)) { e.preventDefault(); const it = ALL[Number(e.key) - 1]; if (it) go(it.key) }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  })
  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark"
    setTheme(next)
    localStorage.setItem("cf-theme", next)
    call("set_theme", next).catch(() => {})
  }

  const Page = ready[page] ?? pages[page]
  const current = ALL.find((i) => i.key === page)
  void SYSTEM
  const status = useMemo(() => {
    if (!app) return { tone: "idle" as Tone, text: "Preview: app not connected" }
    if (!state) return { tone: "idle" as Tone, text: "Connecting" }
    if (state.running) return { tone: "good" as Tone, text: "Playing", pulse: true }
    if (state.analyzing) return { tone: "info" as Tone, text: "Watching", pulse: true }
    if (state.model_problem) return { tone: "warn" as Tone, text: "Not ready" }
    return { tone: "good" as Tone, text: "Ready" }
  }, [app, state])

  return (
    <div className="flex h-svh flex-col overflow-hidden">
    <TitleBar />
    <SidebarProvider className="min-h-0 flex-1 [&_[data-slot=sidebar-container]]:top-9 [&_[data-slot=sidebar-container]]:h-[calc(100svh-2.25rem)]" style={{ "--sidebar-width": "clamp(10rem, 19vw, 15.5rem)" } as React.CSSProperties}>
      <Sidebar collapsible="icon" className="border-r border-sidebar-border">
        <SidebarHeader className="px-3 pt-4 pb-2">
          <button type="button" onClick={() => go("play")} className="crown-brand" aria-label="Crownlab: go to Play">
            <CrownlabMark className="size-9 shrink-0 drop-shadow-sm" />
            <span className="min-w-0 text-left group-data-[collapsible=icon]:hidden">
              <span className="block truncate text-[15px] font-semibold leading-tight tracking-[-0.01em]">Crownlab</span>
              <span className="block truncate text-[12px] text-muted-foreground">Clash Royale AI</span>
            </span>
          </button>
        </SidebarHeader>
        <SidebarContent className="px-1">
          <SidebarGroup className="py-1">
            <SidebarGroupContent>
              <SidebarMenu>
                {MAIN.map((it) => <NavButton key={it.key} it={it} active={(SECTION[page] ?? page) === it.key} go={go}
                  badge={it.key === "setup" && app && !state?.device ? "Start" : undefined} />)}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
          <StatusList />
          {NAV.map((g) => (
            <SidebarGroup key={g.group} className="py-1">
              <SidebarGroupLabel className="h-7 text-[12px] font-medium text-muted-foreground">{g.group}</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {g.items.map((it) => <NavButton key={it.key} it={it} active={page === it.key} go={go} />)}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
        </SidebarContent>
        <SidebarFooter className="px-2 pb-3">
          <div className="mt-1 flex items-center justify-between gap-2 px-2 text-[11.5px] text-muted-foreground group-data-[collapsible=icon]:hidden">
            <span className="tabular" title="Reads the screen and taps through ADB: no game memory, nothing injected">{version ? `v${version}` : ""}</span>
            <UpdateButton />
          </div>
        </SidebarFooter>
      </Sidebar>

      <SidebarInset className="min-h-0 min-w-0 overflow-hidden">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b px-2 sm:px-4">
          <SidebarTrigger aria-label="Toggle navigation" />
          <div className="flex min-w-0 items-center gap-2 text-[13px]">
            {current && <current.icon className="size-4 text-muted-foreground" />}
            <span className="font-medium">{current?.name}</span>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={() => go("play")}
              className="hidden h-8 items-center gap-2 rounded-full border px-3 text-[12.5px] text-foreground hover:bg-accent lg:inline-flex"
              aria-label={`Status: ${status.text}`}>
              <Dot tone={status.tone} pulse={status.pulse} />
              <span>{status.text}</span>
              {state?.model && <span className="max-w-48 truncate text-muted-foreground">· {state.model}</span>}
            </button>
            <Button variant="outline" size="sm" aria-label="Search navigation" className="h-8 gap-2 text-muted-foreground" onClick={() => setPalette(true)}>
              <Search /> <span className="hidden md:inline">Search</span>
              <kbd className="hidden rounded border bg-muted px-1.5 text-[10.5px] font-medium md:inline">Ctrl K</kbd>
            </Button>
            <Button variant="ghost" size="icon" className="size-8" onClick={toggleTheme} aria-label={theme === "dark" ? "Light theme" : "Dark theme"} title="Light / dark (Ctrl+T)">
              {theme === "dark" ? <Sun /> : <Moon />}
            </Button>
          </div>
        </header>
        <main className="min-h-0 flex-1 overflow-y-auto" id="main">
          {/* enter-only: the new page never waits for the old one to fade out */}
            <motion.div key={page} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.12, ease: [0.22, 1, 0.36, 1] }}
              className="mx-auto w-full max-w-[1400px] px-3 py-5 sm:px-6 lg:px-8">
              <Suspense fallback={<Loading rows={6} />}>
                <Shown page={page}><Page go={go} /></Shown>
              </Suspense>
            </motion.div>
        </main>
      </SidebarInset>

      <CommandDialog open={palette} onOpenChange={setPalette} title="Go to" description="Pages of Crownlab">
        <Command>
        <CommandInput placeholder="Go to a page…" />
        <CommandList>
          <CommandEmpty>No page found.</CommandEmpty>
          {[{ group: "Crownlab", items: MAIN }, ...NAV, { group: "Setup & settings", items: INNER }].map((g) => (
            <CommandGroup key={g.group} heading={g.group}>
              {g.items.map((it) => (
                <CommandItem key={it.key} onSelect={() => { setPalette(false); go(it.key) }}>
                  <it.icon className="size-4" /> {it.name}
                </CommandItem>
              ))}
            </CommandGroup>
          ))}
        </CommandList>
        </Command>
      </CommandDialog>
    </SidebarProvider>
    </div>
  )
}

function NavButton({ it, active, go, badge }: { it: NavItem; active: boolean; go: (p: PageKey) => void; badge?: string }) {
  const { setOpenMobile } = useSidebar()
  return (
    <SidebarMenuItem className="relative">
      {active && <motion.span layoutId="crown-nav-active" className="crown-nav-active" transition={{ type: "spring", stiffness: 760, damping: 48, mass: 0.6 }} />}
      <SidebarMenuButton isActive={active} tooltip={it.name} onClick={() => { go(it.key); setOpenMobile(false) }}
        className="relative h-9 gap-3 rounded-lg text-[13.5px] data-[active=true]:bg-transparent data-[active=true]:font-medium data-[active=true]:text-sidebar-accent-foreground [&>svg]:size-[18px] data-[active=true]:[&>svg]:text-primary">
        <it.icon />
        <span className="flex-1 truncate">{it.name}</span>
        {badge && <span className="crown-nav-badge">{badge}</span>}
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

/** Three lights under the main pages: the AI model, the emulator, the game. From the pushed state only. */
function StatusList() {
  const { state, app } = useApp()
  const rows: { name: string; tone: Tone; text: string; pulse?: boolean }[] = !app ? [
    { name: "AI model", tone: "idle", text: "–" }, { name: "Emulator", tone: "idle", text: "–" }, { name: "Game", tone: "idle", text: "–" },
  ] : [
    { name: "AI model", tone: state?.model && !state.model_problem ? "good" : "warn", text: state?.model ? (state.model_problem ? "Not ready" : "Ready") : "None" },
    { name: "Emulator", tone: state?.device ? "good" : "warn", text: state?.device ? `${state.device.emulator} #${state.device.index}` : "Not chosen" },
    { name: "Game", tone: state?.running ? "good" : state?.analyzing ? "info" : "idle", pulse: Boolean(state?.running || state?.analyzing),
      text: state?.running ? "Playing" : state?.analyzing ? "Watching" : "Waiting" },
  ]
  return (
    <SidebarGroup className="py-1 group-data-[collapsible=icon]:hidden">
      <SidebarGroupLabel className="h-7 text-[12px] font-medium text-muted-foreground">Status</SidebarGroupLabel>
      <SidebarGroupContent>
        <ul className="space-y-0.5 px-2" aria-label="Status">
          {rows.map((r) => <li key={r.name} className="flex h-7 items-center gap-2.5 text-[13px]">
            <Dot tone={r.tone} pulse={r.pulse} /><span>{r.name}</span>
            <span className="ml-auto max-w-[55%] truncate text-muted-foreground" title={r.text}>{r.text}</span>
          </li>)}
        </ul>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}

/** Tells the app (and ui_perf.py) when a page has been drawn. */
function Shown({ page, children }: { page: string; children: React.ReactNode }) {
  useEffect(() => {
    const id = requestAnimationFrame(() => { call("page_shown", page).catch(() => {}) })
    return () => cancelAnimationFrame(id)
  }, [page])
  return <>{children}</>
}

type UpdateInfo = { packaged: boolean; available: boolean; count?: number; changes?: string[]; new_version?: string; rebuild?: boolean; why?: string }

/** Update from the folder this copy was built from (royale.updater): checked on start and every 10 minutes. */
function UpdateButton() {
  const { app } = useApp()
  const [info, setInfo] = useState<UpdateInfo | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!app) return
    const check = () => call<UpdateInfo>("update_status").then(setInfo).catch(() => {})
    check()
    const id = window.setInterval(check, 600_000)
    return () => window.clearInterval(id)
  }, [app])
  if (!info?.packaged || !(info.available || info.rebuild)) return <span>Screen-only AI</span>
  const apply = () => {
    if (!info.available) { toast.warning(info.why ?? "This update needs a full rebuild."); return }
    setBusy(true)
    call<{ ok?: boolean; error?: string }>("update_apply").then((r) => {
      if (r?.ok) toast.message("Updating: Crownlab will open again in a few seconds.", { duration: Infinity })
      else { toast.error(r?.error ?? "Could not start the update."); setBusy(false) }
    }).catch((e) => { toast.error(String(e)); setBusy(false) })
  }
  const head = `${info.count} new ${info.count === 1 ? "change" : "changes"}${info.new_version ? ` · v${info.new_version}` : ""}`
  const title = info.available ? [head, ...(info.changes ?? []).slice(0, 6)].join(String.fromCharCode(10)) : info.why
  return (
    <motion.button type="button" className="crown-update" onClick={apply} disabled={busy} title={title}
      initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18 }}>
      <Download className="size-3.5" />{busy ? "Updating…" : "Update"}
    </motion.button>
  )
}
