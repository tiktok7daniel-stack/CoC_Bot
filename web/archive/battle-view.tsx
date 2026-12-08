// A simulated battle drawn inside the app (no external window): the 18 x 32 arena of CRForge's frame events, seen
// from seat 0 (our side at the bottom). Everything drawn comes from the engine's frame: units, towers' life, both
// hands and elixir. Colours come from the theme tokens, so it reads in light and dark.
import { useEffect, useRef } from "react"
import { cn } from "@/lib/utils"

export type SimUnit = { side: 0 | 1; card: string; x: number; y: number; life: number; flying: boolean; building: boolean; deploying: boolean }
export type SimFrame = {
  engine: string; tick: number; seconds: number; elixir: [number, number]
  hands: { card: string; cost: number; ready: boolean }[][]
  towers: [number[], number[]]            // [ours, theirs], each [left, right, king] life 0..1
  units: SimUnit[]; balance: number; done: boolean; winner: number | null
}
export type SimDecision = { tick: number; seat: number; card: string; x: number; y: number; confidence: number | null }

const W = 18, H = 32
// tower spots in tiles (seat 0 view): left, right, king
const OUR = [[3.5, 6.5], [14.5, 6.5], [9, 3]], THEIR = [[3.5, 25.5], [14.5, 25.5], [9, 29]]

function css(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888"
}

export function BattleView({ frame, decisions = [], className }: { frame: SimFrame | null; decisions?: SimDecision[]; className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    if (!c) return
    const box = c.getBoundingClientRect()
    const dpr = window.devicePixelRatio || 1
    c.width = Math.max(1, Math.round(box.width * dpr))
    c.height = Math.max(1, Math.round(box.height * dpr))
    const g = c.getContext("2d")
    if (!g) return
    g.setTransform(dpr, 0, 0, dpr, 0, 0)
    const cw = box.width, ch = box.height
    const s = Math.min(cw / W, ch / H)
    const ox = (cw - W * s) / 2, oy = (ch - H * s) / 2
    const px = (x: number) => ox + x * s
    const py = (y: number) => oy + (H - y) * s
    const [bg, line, ours, theirs, muted, fg, river] = ["--card", "--border", "--info", "--destructive", "--muted", "--foreground", "--elixir"].map(css)
    g.clearRect(0, 0, cw, ch)
    g.fillStyle = bg
    g.fillRect(ox, oy, W * s, H * s)
    g.strokeStyle = line
    g.lineWidth = 1
    for (let x = 0; x <= W; x++) { g.beginPath(); g.moveTo(px(x), py(0)); g.lineTo(px(x), py(H)); g.globalAlpha = x % 3 ? 0.35 : 0.7; g.stroke() }
    for (let y = 0; y <= H; y++) { g.beginPath(); g.moveTo(px(0), py(y)); g.lineTo(px(W), py(y)); g.globalAlpha = y % 4 ? 0.35 : 0.7; g.stroke() }
    g.globalAlpha = 0.18
    g.fillStyle = river
    g.fillRect(px(0), py(17), W * s, s * 2)               // the river (rows 15-16)
    g.globalAlpha = 1
    if (!frame) return
    const tower = (pos: number[][], lives: number[], color: string) => {
      pos.forEach(([x, y], i) => {
        const life = lives[i] ?? 0
        const r = (i === 2 ? 2 : 1.5) * s
        g.fillStyle = life > 0 ? color : muted
        g.globalAlpha = life > 0 ? 0.85 : 0.5
        g.fillRect(px(x) - r, py(y) - r, r * 2, r * 2)
        g.globalAlpha = 1
        g.fillStyle = fg
        g.font = `600 ${Math.max(9, s * 0.62)}px Inter, system-ui, sans-serif`
        g.textAlign = "center"
        g.fillText(`${Math.round(life * 100)}%`, px(x), py(y) + r + Math.max(10, s * 0.75))
      })
    }
    tower(OUR, frame.towers[0], ours)
    tower(THEIR, frame.towers[1], theirs)
    for (const u of frame.units) {
      const r = (u.building ? 0.8 : 0.5) * s
      g.globalAlpha = u.deploying ? 0.45 : 1
      g.fillStyle = u.side === 0 ? ours : theirs
      g.beginPath()
      if (u.flying) { g.moveTo(px(u.x), py(u.y) - r); g.lineTo(px(u.x) + r, py(u.y)); g.lineTo(px(u.x), py(u.y) + r); g.lineTo(px(u.x) - r, py(u.y)); g.closePath() }
      else g.arc(px(u.x), py(u.y), r, 0, Math.PI * 2)
      g.fill()
      g.globalAlpha = 1
      g.fillStyle = fg
      g.fillRect(px(u.x) - r, py(u.y) - r - 4, 2 * r * Math.max(0, Math.min(1, u.life)), 2.5)
    }
    const recent = decisions.filter((d) => frame.tick - d.tick < 40)
    for (const d of recent) {
      g.strokeStyle = d.seat === 0 ? ours : theirs
      g.lineWidth = 2
      g.strokeRect(px(d.x), py(d.y + 1), s, s)
      g.fillStyle = fg
      g.font = `500 ${Math.max(9, s * 0.55)}px Inter, system-ui, sans-serif`
      g.textAlign = "left"
      g.fillText(d.card.replace(/_/g, " "), px(d.x) + s + 3, py(d.y) - 2)
    }
  }, [frame, decisions])
  return <canvas ref={ref} className={cn("mx-auto block aspect-[18/32] h-[min(58vh,640px)] w-auto max-w-full rounded-lg ring-1 ring-border", className)} role="img"
    aria-label={frame ? `Simulated battle at ${frame.seconds.toFixed(1)} s, ${frame.units.length} units` : "No battle yet"} />
}

export function HandRow({ hand, elixir, label }: { hand?: { card: string; cost: number; ready: boolean }[]; elixir?: number; label: string }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-[12px] text-muted-foreground">
        <span>{label}</span>
        <span className="tabular font-medium text-foreground">{elixir != null ? `${elixir.toFixed(1)} elixir` : "–"}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-elixir transition-[width] duration-150" style={{ width: `${Math.min(100, (elixir ?? 0) * 10)}%` }} />
      </div>
      <div className="grid grid-cols-4 gap-1.5">
        {(hand ?? []).slice(0, 4).map((c, i) => (
          <div key={i} className={cn("truncate rounded-md px-2 py-1 text-[11.5px] ring-1 ring-border", c.ready ? "bg-card" : "bg-muted text-muted-foreground")} title={`${c.card} · ${c.cost}`}>
            <span className="tabular font-semibold">{c.cost}</span> {c.card.replace(/_/g, " ")}
          </div>
        ))}
        {!hand?.length && <div className="col-span-4 text-[12px] text-muted-foreground">–</div>}
      </div>
    </div>
  )
}
