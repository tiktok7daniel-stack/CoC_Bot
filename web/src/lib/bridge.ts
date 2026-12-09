// The one way the page talks to the Python app.
// In the app: Qt WebChannel object `cf` (src/qt_ui/web/bridge.py). In tests / Storybook: POST /bridge on
// scripts/web_bridge_server.py, which serves the same real data and answers "needs the app" for live actions.

type Answer = { data?: unknown; error?: string; app?: boolean; where?: string[] }
type QtBridge = {
  request: (rid: string, name: string, args: string) => void
  answered: { connect: (fn: (rid: string, json: string) => void) => void }
  pushed: { connect: (fn: (json: string) => void) => void }
  window?: { connect: (fn: (json: string) => void) => void }
}

declare global {
  interface Window {
    qt?: { webChannelTransport: unknown }
    QWebChannel?: new (t: unknown, cb: (ch: { objects: { cf: QtBridge } }) => void) => unknown
    cfGo?: (page: string) => void
  }
}

export class BridgeError extends Error {
  needsApp: boolean
  constructor(message: string, needsApp = false) {
    super(message)
    this.needsApp = needsApp
  }
}

let qt: QtBridge | null = null
let root = ""
let officialRoot = ""
const waiting = new Map<string, { ok: (v: unknown) => void; bad: (e: Error) => void }>()
const listeners = new Set<(state: AppState) => void>()
const windowListeners = new Set<(w: WindowState) => void>()
let seq = 0
let ready: Promise<void> | null = null

export const inApp = () => Boolean(window.qt?.webChannelTransport)

function connect(): Promise<void> {
  if (ready) return ready
  ready = new Promise((resolve) => {
    if (!inApp() || !window.QWebChannel) {
      resolve()
      return
    }
    new window.QWebChannel(window.qt!.webChannelTransport, (ch) => {
      qt = ch.objects.cf
      qt.answered.connect((rid, json) => {
        const w = waiting.get(rid)
        if (!w) return
        waiting.delete(rid)
        const a = JSON.parse(json) as Answer
        if (a.error) w.bad(new BridgeError(a.error))
        else w.ok(a.data)
      })
      qt.pushed.connect((json) => {
        const s = JSON.parse(json) as AppState
        listeners.forEach((fn) => fn(s))
      })
      qt.window?.connect((json) => {
        const w = JSON.parse(json) as WindowState
        windowListeners.forEach((fn) => fn(w))
      })
      resolve()
    })
  })
  return ready
}

export async function call<T = unknown>(name: string, ...args: unknown[]): Promise<T> {
  await connect()
  if (qt) {
    const rid = `r${++seq}`
    return new Promise<T>((ok, bad) => {
      waiting.set(rid, { ok: ok as (v: unknown) => void, bad })
      qt!.request(rid, name, JSON.stringify(args))
    })
  }
  const res = await fetch("/bridge", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, args }) })
  const a = (await res.json()) as Answer
  if (a.error) throw new BridgeError(a.error === "needs the app" ? "Available in the app" : a.error, a.app === false)
  return a.data as T
}

/** A picture path relative to the app folder -> a URL the page can load. */
export function fileUrl(rel?: string | null): string | undefined {
  if (!rel) return undefined
  // official pictures verified on this PC live in ~/.CoC_Bot/official_art, outside the app (never bundled)
  const official = rel.startsWith("official_art/") ? rel.slice("official_art/".length) : null
  if (inApp()) return (official != null ? `file:///${officialRoot}/${official}` : `file:///${root}/${rel}`).replace(/\/{4,}/, "///")
  return official != null ? `/official/${official}` : `/files/${rel}`
}

export async function init(): Promise<{ version: string; app: boolean }> {
  const info = await call<{ version: string; root: string; official_root?: string }>("info")
  root = info.root
  officialRoot = info.official_root ?? ""
  return { version: info.version, app: Boolean(qt) }
}

export function onState(fn: (s: AppState) => void) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export type WindowState = { maximized: boolean; fullscreen: boolean; minimized: boolean; active: boolean; title: string }

/** The window's state (maximized / full screen) whenever it changes; only in the app. */
export function onWindow(fn: (w: WindowState) => void) {
  windowListeners.add(fn)
  return () => windowListeners.delete(fn)
}

export type AppState = {
  session?: {
    active: boolean; device: string | null; model: string | null; mode: string | null; deck: string[]
    record_only: boolean; reason: string
    frame: { id: number; source: string; age_ms: number; bounds: number[] } | null
    memory: { status: string; reason: string; version?: number }
    decision: { command: string; frame: number; model: string; action_id: string } | null
    recording: { running: boolean; reason: string; folder: string | null }
  }
  memory_backend?: { larryzero: { ready: boolean; reason: string }; access: { enabled: boolean; reason: string } }
  app: boolean
  t: number
  models: { index: number; name: string; key: string }[]
  model_index: number
  model: string | null
  model_problem: string
  decks: { index: number; name: string; cards: string[] }[]
  deck_index: number
  active_deck: { id: string; name: string; cards: string[]; playable: boolean } | null
  modes: { index: number; name: string; key: string }[]
  account: string | null
  language: "en" | "ar"
  can_record: boolean
  notices: { id: number; text: string; kind: string; persistent: boolean }[]
  mode_index: number
  matches: number
  running: boolean
  analyzing: boolean
  can_start: boolean
  can_watch: boolean
  start_reason: string
  status: string
  fps: number | null
  decision: string
  device: { emulator: string; index: number | string; name?: string; title?: string
    running?: boolean | null; adb_ready?: boolean | null; game_open?: boolean | null } | null
  server_online: boolean
  inference: { n: number; p50: number; p95: number; p99: number } | null
  theme: string
  error?: string
}
