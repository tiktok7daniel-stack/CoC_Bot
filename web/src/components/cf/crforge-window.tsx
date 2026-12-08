// CRForge's own visualizer as a part of Crownlab. Nothing of the battle is drawn here: CRForge's window (its arena,
// hands, overlays, its keys and buttons) is made a child window of Crownlab's own window, in the place this component
// leaves for it, so it looks and works exactly as CRForge made it and moves, hides and closes with Crownlab.
// This component only says where that place is, and opens / closes / steers it.
import { useEffect, useLayoutEffect, useState } from "react"
import { Pause, Play, Power, RotateCcw, Square } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Label } from "@/components/ui/label"
import { ErrorState, Loading, Pill, Seg, type Tone } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import { call, inApp } from "@/lib/bridge"
import type { SimOptions } from "@/components/cf/sim-runner"

type Status = {
  state: "idle" | "starting" | "opening" | "open" | "closed" | "error"; note: string; mode: string | null
  battles: number; score: [number, number, number]; results: { crowns: [number, number]; time: string }[]
  halted: string | null; window: boolean; problem: string
  decisions: { seat: number; tick: number; card: string }[]; decision_count: number
}
type Replay = { path: string; name: string; size_kb: number }

const TONE: Record<Status["state"], Tone> = { idle: "idle", starting: "info", opening: "info", open: "good", closed: "idle", error: "bad" }
const kept: Record<string, Record<string, string>> = {}

function Pick({ id, label, value, set, items }: { id: string; label: string; value: string; set: (v: string) => void; items: { k: string; n: string; off?: boolean }[] }) {
  return (
    <div className="grid min-w-[150px] flex-1 gap-1">
      <Label htmlFor={id} className="text-[11.5px] text-muted-foreground">{label}</Label>
      <Select value={value} onValueChange={set}>
        <SelectTrigger id={id} className="h-8 w-full"><SelectValue /></SelectTrigger>
        <SelectContent>{items.map((i) => <SelectItem key={i.k} value={i.k} disabled={i.off}>{i.n}</SelectItem>)}</SelectContent>
      </Select>
    </div>
  )
}

/** The page's place for CRForge's window: its rectangle goes to the app whenever it moves or changes size. */
function useSlot(shown: boolean) {
  // a callback ref: the place appears only after the options have loaded, and the effect must see it then
  const [el, setEl] = useState<HTMLDivElement | null>(null)
  useLayoutEffect(() => {
    if (!inApp()) return
    const send = () => {
      if (!el) { call("crforge_place", null, false).catch(() => {}); return }
      const r = el.getBoundingClientRect()
      // the part of the place inside the scrolling page: CRForge never covers the header or the title bar
      const m = (document.getElementById("main") ?? document.body).getBoundingClientRect()
      const top = Math.max(r.top, m.top), bottom = Math.min(r.bottom, m.bottom)
      const left = Math.max(r.left, m.left), right = Math.min(r.right, m.right)
      const clip = { x: left, y: top, w: Math.max(0, right - left), h: Math.max(0, bottom - top) }
      call("crforge_place", { x: r.left, y: r.top, w: r.width, h: r.height, clip }, shown && clip.w > 0 && clip.h > 0).catch(() => {})
    }
    send()
    if (!el) return
    const ro = new ResizeObserver(send)
    ro.observe(el)
    window.addEventListener("resize", send)
    document.addEventListener("scroll", send, true)
    const t = window.setInterval(send, 500)            // the sidebar folding moves it without a resize of its own
    return () => { ro.disconnect(); window.removeEventListener("resize", send); document.removeEventListener("scroll", send, true); window.clearInterval(t); call("crforge_place", null, false).catch(() => {}) }
  }, [el, shown])
  return setEl
}

export function CRForgeWindow({ section, defaults, seatFilter }: { section: string; defaults?: Record<string, string>; seatFilter?: (p: SimOptions["policies"][number]) => boolean }) {
  const opts = useCall<SimOptions>("sim_options")
  const replays = useCall<Replay[]>("crforge_replays")
  const [st, setSt] = useState<Status | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [o, setO] = useState<Record<string, string>>(() => kept[section] ?? { mode: "battle", seat0: "board", seat1: "human", deck0: "hog", deck1: "hog", replay: "", speed: "1", ...defaults })
  useEffect(() => { kept[section] = o }, [o, section])
  const set = (k: string) => (v: string) => setO((s) => ({ ...s, [k]: v }))
  const [paused, setPaused] = useState(false)

  useEffect(() => {
    if (!inApp()) return
    let alive = true
    const tick = () => call<Status>("crforge_status").then((s) => alive && setSt(s)).catch(() => {})
    tick()
    const t = window.setInterval(tick, 700)
    return () => { alive = false; window.clearInterval(t) }
  }, [])
  const slot = useSlot(Boolean(st?.window))

  const act = async (name: string, ...args: unknown[]) => {
    setErr(null)
    try { const s = await call<Status | { ok: boolean }>(name, ...args); if ("state" in (s as Status)) setSt(s as Status) } catch (e) { setErr((e as Error).message) }
  }
  if (opts.error) return <ErrorState error={opts.error} retry={opts.reload} />
  if (!opts.data) return <Loading rows={4} />
  const cardsOf = (k: string) => opts.data!.decks.find((d) => d.key === k)?.cards ?? []
  const players = [{ k: "human", n: "By hand" }, ...opts.data.policies.filter((p) => !seatFilter || seatFilter(p) || !p.firstlight).map((p) => ({ k: p.key, n: p.name + (p.why ? " (missing files)" : ""), off: Boolean(p.why) }))]
  const decks = opts.data.decks.map((d) => ({ k: d.key, n: d.name }))
  const open = () => {
    if (o.mode === "plain") return act("crforge_open", { mode: "plain" })
    if (o.mode === "replay") return act("crforge_open", { mode: "replay", path: o.replay })
    return act("crforge_open", { mode: "battle", seat0: o.seat0, seat1: o.seat1, deck0: cardsOf(o.deck0), deck1: cardsOf(o.deck1) })
  }
  const live = st && ["starting", "opening", "open"].includes(st.state)
  const battle = st?.mode === "battle" && st.state === "open"
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3 rounded-lg border bg-card p-3">
        <div className="grid gap-1"><span className="text-[11.5px] text-muted-foreground">Open</span>
          <Seg label="What CRForge opens" value={o.mode} set={set("mode")} items={[{ k: "battle", n: "Battle" }, { k: "plain", n: "Visualizer" }, { k: "replay", n: "Replay" }]} /></div>
        {o.mode === "battle" && <>
          <Pick id={`${section}-s0`} label="Blue (bottom)" value={o.seat0} set={set("seat0")} items={players} />
          <Pick id={`${section}-d0`} label="Blue deck" value={o.deck0} set={set("deck0")} items={decks} />
          <Pick id={`${section}-s1`} label="Red (top)" value={o.seat1} set={set("seat1")} items={players} />
          <Pick id={`${section}-d1`} label="Red deck" value={o.deck1} set={set("deck1")} items={decks} />
        </>}
        {o.mode === "replay" && (replays.data?.length
          ? <Pick id={`${section}-r`} label="Replay file" value={o.replay} set={set("replay")} items={replays.data.map((r) => ({ k: r.path, n: `${r.name} · ${r.size_kb} KB` }))} />
          : <p className="text-[12px] text-muted-foreground">No CRForge replay files on this PC.</p>)}
        {o.mode === "plain" && <p className="max-w-[420px] text-[12px] text-muted-foreground">CRForge's Debug Visualizer as CRForge itself starts it: its own decks, both sides by hand.</p>}
        <div className="ml-auto flex flex-wrap gap-2">
          <Button size="sm" onClick={open} disabled={!inApp() || Boolean(st?.problem) || (o.mode === "replay" && !o.replay)}><Power /> {live ? "Open again" : "Open CRForge"}</Button>
          {battle && <>
            <Button size="sm" variant="outline" onClick={() => { act("crforge_command", paused ? "resume" : "pause"); setPaused(!paused) }}>{paused ? <Play /> : <Pause />}{paused ? "Resume" : "Pause"}</Button>
            <Button size="sm" variant="outline" onClick={() => { act("crforge_command", "restart"); setPaused(false) }}><RotateCcw /> Restart</Button>
          </>}
          {live && <Button size="sm" variant="destructive" onClick={() => act("crforge_close")}><Square /> Close</Button>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
        <Pill tone={st ? TONE[st.state] : "idle"}>{!inApp() ? "Opens in the app" : st ? `CRForge window · ${st.state}` : "–"}</Pill>
        {st?.note && <span className="text-muted-foreground">{st.note}</span>}
        {st?.mode === "battle" && st.battles > 0 && <span>Battles <b className="tabular">{st.battles}</b> · Blue–Red–Draw <b className="tabular">{st.score.join("–")}</b> · decisions <b className="tabular">{st.decision_count}</b></span>}
        {st?.halted && <Pill tone="warn">Stopped: {st.halted}</Pill>}
        {(err || st?.problem) && <span className="text-destructive">{err || st?.problem}</span>}
      </div>
      <div ref={slot} data-testid="crforge-slot" aria-label="CRForge's window"
        className="relative h-[calc(100vh-270px)] min-h-[420px] w-full overflow-hidden rounded-lg border bg-muted/40">
        {!st?.window && <div className="absolute inset-0 grid place-items-center p-6 text-center text-[13px] text-muted-foreground">
          {st && ["starting", "opening"].includes(st.state) ? (st.note || "Opening CRForge…") : "CRForge opens here, as a part of Crownlab, exactly as CRForge draws it."}</div>}
      </div>
    </div>
  )
}
