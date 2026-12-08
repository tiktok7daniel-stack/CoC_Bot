import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType, type LazyExoticComponent } from "react"
import type { PageKey, PageProps } from "@/lib/nav"
import { MotionConfig, motion } from "motion/react"
import {
  Bot, BookOpenCheck, Film, FlaskConical, Gauge, GraduationCap, History, Layers, LayoutDashboard, Library,
  MonitorSmartphone, Moon, Play, Radar, Search, Settings, Sun,
} from "lucide-react"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Button } from "@/components/ui/button"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader,
  SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider,
} from "@/components/ui/sidebar"
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { Crest, Dot, type Tone } from "@/components/cf/kit"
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
  training: () => import("@/pages/training"),
  simulation: () => import("@/pages/simulation"),
  replays: () => import("@/pages/replays"),
  history: () => import("@/pages/history"),
  performance: () => import("@/pages/performance"),
  knowledge: () => import("@/pages/knowledge"),
  device: () => import("@/pages/device"),
  settings: () => import("@/pages/settings"),
}
const pages = Object.fromEntries(Object.entries(load).map(([k, f]) => [k, lazy(f)])) as Record<PageKey, LazyExoticComponent<ComponentType<PageProps>>>
/** Pages whose code is here already: rendered directly, so React does not suspend (its fallback throttle is 300 ms). */
const ready: Partial<Record<PageKey, ComponentType<PageProps>>> = {}
for (const [k, f] of Object.entries(load) as [PageKey, (typeof load)[PageKey]][]) load[k] = () => f().then((m) => { ready[k] = m.default; return m })
export type { PageKey }

type NavItem = { key: PageKey; name: string; icon: ComponentType<{ className?: string }> }
export const NAV: { group: string; items: NavItem[] }[] = [
  { group: "Play", items: [
    { key: "dashboard", name: "Home", icon: LayoutDashboard },
    { key: "play", name: "Play", icon: Play },
    { key: "live", name: "Live", icon: Radar },
  ] },
  { group: "Library", items: [
    { key: "decks", name: "Decks", icon: Layers },
    { key: "cards", name: "Cards", icon: Library },
    { key: "models", name: "AI Models", icon: Bot },
  ] },
  { group: "Improve", items: [
    { key: "training", name: "Training Lab", icon: GraduationCap },
    { key: "simulation", name: "Simulation", icon: FlaskConical },
    { key: "replays", name: "Replays", icon: Film },
  ] },
  { group: "Insights", items: [
    { key: "history", name: "Match History", icon: History },
    { key: "performance", name: "Performance", icon: Gauge },
    { key: "knowledge", name: "Knowledge", icon: BookOpenCheck },
  ] },
]
const SYSTEM: NavItem[] = [
  { key: "device", name: "Device", icon: MonitorSmartphone },
  { key: "settings", name: "Settings", icon: Settings },
]
const ALL = [...NAV.flatMap((g) => g.items), ...SYSTEM]

function readPage(): PageKey {
  const h = window.location.hash.replace(/^#\/?/, "") as PageKey
  return h in pages ? h : "dashboard"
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

function Shell() {
  const [page, setPage] = useState<PageKey>(readPage)
  const [theme, setTheme] = useState(initialTheme)
  const [version, setVersion] = useState("")
  const [palette, setPalette] = useState(false)
  const { state, app } = useApp()

  useEffect(() => { document.documentElement.classList.toggle("dark", theme === "dark") }, [theme])
  useEffect(() => {
    init().then((i) => setVersion(i.version)).catch(() => setVersion(""))
    call("page_ready").catch(() => {})
    const idle = window.requestIdleCallback ?? ((f: () => void) => window.setTimeout(f, 300))
    idle(() => { for (const f of Object.values(load)) f().catch(() => {}) })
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
  useEffect(() => { window.cfGo = (p: string) => go(p as PageKey) }, [go])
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
  const status = useMemo(() => {
    if (!app) return { tone: "idle" as Tone, text: "Preview: app not connected" }
    if (!state) return { tone: "idle" as Tone, text: "Connecting" }
    if (state.running) return { tone: "good" as Tone, text: "Playing", pulse: true }
    if (state.analyzing) return { tone: "info" as Tone, text: "Watching", pulse: true }
    if (state.model_problem) return { tone: "warn" as Tone, text: "Not ready" }
    return { tone: "good" as Tone, text: "Ready" }
  }, [app, state])

  return (
    <SidebarProvider className="h-svh" style={{ "--sidebar-width": "15.5rem" } as React.CSSProperties}>
      <Sidebar collapsible="icon" className="border-r border-sidebar-border">
        <SidebarHeader className="px-3 pt-4 pb-2">
          <div className="flex items-center gap-2.5 px-1">
            <Crest className="size-8 shrink-0" />
            <div className="min-w-0 leading-tight group-data-[collapsible=icon]:hidden">
              <div className="text-[14.5px] font-semibold tracking-tight text-sidebar-accent-foreground">Clash Farmer</div>
              <div className="text-[11.5px] text-muted-foreground">Ultimate</div>
            </div>
          </div>
        </SidebarHeader>
        <SidebarContent className="px-1">
          {NAV.map((g) => (
            <SidebarGroup key={g.group} className="py-1">
              <SidebarGroupLabel className="h-7 text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">{g.group}</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {g.items.map((it) => <NavButton key={it.key} it={it} active={page === it.key} go={go} />)}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
        </SidebarContent>
        <SidebarFooter className="px-2 pb-3">
          <SidebarMenu>
            {SYSTEM.map((it) => <NavButton key={it.key} it={it} active={page === it.key} go={go} />)}
          </SidebarMenu>
          <div className="mt-1 flex items-center justify-between px-2 text-[11.5px] text-muted-foreground group-data-[collapsible=icon]:hidden">
            <span className="tabular">{version ? `v${version}` : ""}</span>
            <span>Screen-only AI</span>
          </div>
        </SidebarFooter>
      </Sidebar>

      <SidebarInset className="min-w-0 overflow-hidden">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b px-5">
          <div className="flex min-w-0 items-center gap-2 text-[13px]">
            {current && <current.icon className="size-4 text-muted-foreground" />}
            <span className="font-medium">{current?.name}</span>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={() => go("play")}
              className="hidden h-8 items-center gap-2 rounded-full border px-3 text-[12.5px] text-foreground hover:bg-accent sm:inline-flex"
              aria-label={`Status: ${status.text}`}>
              <Dot tone={status.tone} pulse={status.pulse} />
              <span>{status.text}</span>
              {state?.model && <span className="max-w-48 truncate text-muted-foreground">· {state.model}</span>}
            </button>
            <Button variant="outline" size="sm" className="h-8 gap-2 text-muted-foreground" onClick={() => setPalette(true)}>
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
              transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}
              className="mx-auto w-full max-w-[1400px] px-6 py-6 lg:px-8">
              <Suspense fallback={<Loading rows={6} />}>
                <Shown page={page}><Page go={go} /></Shown>
              </Suspense>
            </motion.div>
        </main>
      </SidebarInset>

      <CommandDialog open={palette} onOpenChange={setPalette} title="Go to" description="Pages of Clash Farmer Ultimate">
        <Command>
        <CommandInput placeholder="Go to a page…" />
        <CommandList>
          <CommandEmpty>No page found.</CommandEmpty>
          {[...NAV, { group: "System", items: SYSTEM }].map((g) => (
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
  )
}

function NavButton({ it, active, go }: { it: NavItem; active: boolean; go: (p: PageKey) => void }) {
  return (
    <SidebarMenuItem>
      <SidebarMenuButton isActive={active} tooltip={it.name} onClick={() => go(it.key)}
        className="h-9 gap-3 rounded-lg text-[13.5px] data-[active=true]:bg-sidebar-accent data-[active=true]:font-medium data-[active=true]:text-sidebar-accent-foreground [&>svg]:size-[18px] data-[active=true]:[&>svg]:text-primary">
        <it.icon />
        <span>{it.name}</span>
      </SidebarMenuButton>
    </SidebarMenuItem>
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
