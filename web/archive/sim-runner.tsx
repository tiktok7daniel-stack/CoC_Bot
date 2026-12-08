// Run simulated battles inside the app: choose engine, both players and both decks, start, watch the battle drawn
// from CRForge's frames, see each decision, the score, and the Game Observer beside the seat view (Unified Game State).
import { useEffect, useMemo, useState } from "react"
import { Pause, Play, Square, Gauge } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Label } from "@/components/ui/label"
import { Input } from "@/components/ui/input"
import { BattleView, HandRow } from "@/components/cf/battle-view"
import { ErrorState, Loading, Panel, Pill, Seg, type Tone } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import { useJob, type JobView, type UState, type Fidelity } from "@/lib/use-job"

export type SimOptions = {
  engines: string[]; primary: string
  policies: { key: string; name: string; firstlight: boolean; hog_only?: boolean; why: string }[]
  decks: { key: string; name: string; cards: string[] }[]
  replays: { path: string; name: string }[]
}

const STATUS: Record<string, Tone> = { running: "good", starting: "info", stopping: "warn", finished: "idle", failed: "bad", stopped: "idle" }
const kept: Record<string, Record<string, string>> = {}

function Pick({ label, value, set, items, id }: { label: string; value: string; set: (v: string) => void; items: { k: string; n: string; off?: string }[]; id: string }) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id} className="text-[12px] text-muted-foreground">{label}</Label>
      <Select value={value} onValueChange={set}>
        <SelectTrigger id={id} className="h-9 w-full"><SelectValue /></SelectTrigger>
        <SelectContent>
          {items.map((i) => <SelectItem key={i.k} value={i.k} disabled={Boolean(i.off)}>{i.n}{i.off ? ` (${i.off})` : ""}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  )
}

export function JobStatus({ job }: { job: JobView | null }) {
  if (!job) return <Pill>Nothing running</Pill>
  return <Pill tone={STATUS[job.status] ?? "idle"}>{job.title || job.kind} · {job.status}</Pill>
}

export function SimRunner({ section, policyFilter, defaults }: { section: string; policyFilter?: (p: SimOptions["policies"][number]) => boolean; defaults?: Record<string, string> }) {
  const opts = useCall<SimOptions>("sim_options")
  const { job, error, live, start, stop, command } = useJob(section)
  const [o, setO] = useState<Record<string, string>>(() => kept[section] ?? { engine: "crforge", policy: "board", opponent: "random", deck: "hog", opponent_deck: "hog", battles: "1", speed: "1", ...defaults })
  useEffect(() => { kept[section] = o }, [o, section])
  const set = (k: string) => (v: string) => setO((s) => ({ ...s, [k]: v }))
  const [paused, setPaused] = useState(false)
  const policies = useMemo(() => (opts.data?.policies ?? []).filter((p) => !policyFilter || policyFilter(p)), [opts.data, policyFilter])
  const all = opts.data?.policies ?? []
  if (opts.error) return <ErrorState error={opts.error} retry={opts.reload} />
  if (!opts.data) return <Loading rows={5} />
  const deckItems = opts.data.decks.map((d) => ({ k: d.key, n: d.name }))
  const pol = (list: SimOptions["policies"]) => list.map((p) => ({ k: p.key, n: p.name, off: p.why ? "missing files" : undefined }))
  const hogOnly = [o.policy, o.opponent].some((k) => all.find((p) => p.key === k)?.hog_only)
  const go = () => start("watch", { engine: o.engine, policy: o.policy, opponent: o.opponent, deck: o.deck, opponent_deck: o.opponent_deck, battles: Number(o.battles) || 1, speed: Number(o.speed), observe: true }, `${o.policy} vs ${o.opponent}`)
  const f = job?.frame ?? null
  return (
    <div className="grid gap-4 xl:grid-cols-[320px_minmax(0,1fr)_340px]">
      <Panel className="gap-3">
        <div className="text-[14px] font-semibold">Battle setup</div>
        <Pick id={`${section}-engine`} label="Engine" value={o.engine} set={set("engine")} items={opts.data.engines.map((e) => ({ k: e, n: e === "crforge" ? "CRForge (primary)" : "C++ engine" }))} />
        <Pick id={`${section}-policy`} label="Our player" value={o.policy} set={set("policy")} items={pol(policies)} />
        <Pick id={`${section}-deck`} label="Our deck" value={o.deck} set={set("deck")} items={deckItems} />
        <Pick id={`${section}-opp`} label="Opponent" value={o.opponent} set={set("opponent")} items={pol(all)} />
        <Pick id={`${section}-odeck`} label="Opponent deck" value={o.opponent_deck} set={set("opponent_deck")} items={deckItems} />
        {hogOnly && <p className="text-[12px] text-warning">A Hog 2.6 specialist plays only Hog 2.6: choose that deck for it.</p>}
        <div className="grid grid-cols-2 gap-2">
          <div className="grid gap-1.5"><Label htmlFor={`${section}-n`} className="text-[12px] text-muted-foreground">Battles</Label>
            <Input id={`${section}-n`} type="number" min={1} max={50} value={o.battles} onChange={(e) => set("battles")(e.target.value)} className="h-9" /></div>
          <div className="grid gap-1.5"><Label className="text-[12px] text-muted-foreground">Speed</Label>
            <Seg label="Speed" value={o.speed} set={(v) => { set("speed")(v); if (live) command("speed", Number(v)) }} items={[{ k: "1", n: "1x" }, { k: "4", n: "4x" }, { k: "0", n: "Max" }]} /></div>
        </div>
        <div className="flex flex-wrap gap-2 pt-1">
          {!live ? <Button onClick={go}><Play /> Start battle</Button> : <>
            <Button variant="outline" onClick={() => { command(paused ? "resume" : "pause"); setPaused(!paused) }}>{paused ? <Play /> : <Pause />}{paused ? "Resume" : "Pause"}</Button>
            <Button variant="destructive" onClick={stop}><Square /> Stop</Button></>}
        </div>
        <JobStatus job={job} />
        {error && <p className="text-[12px] text-destructive">{error.message}</p>}
        {job?.error && <p className="break-words text-[12px] text-destructive">{job.error}</p>}
        {job?.score && <div className="text-[13px]">Score <span className="tabular font-semibold">{job.score.wins}–{job.score.losses}</span>{job.score.draws ? ` · ${job.score.draws} draws` : ""}</div>}
      </Panel>
      <Panel className="gap-3">
        <div className="flex items-center gap-2 text-[13px]">
          <Gauge className="size-4 text-muted-foreground" />
          <span className="font-medium">{f ? `${f.engine} · ${f.seconds.toFixed(1)} s · tick ${f.tick}` : "No battle yet"}</span>
          {f?.done && <Pill tone="info">{f.winner === 0 ? "We won" : f.winner === 1 ? "They won" : "Draw"}</Pill>}
        </div>
        <HandRow label="Opponent" hand={f?.hands[1]} elixir={f?.elixir[1]} />
        <BattleView frame={f} decisions={job?.decisions} />
        <HandRow label="Us" hand={f?.hands[0]} elixir={f?.elixir[0]} />
      </Panel>
      <div className="space-y-4">
        <StatePanel state={job?.state ?? null} />
        <Panel className="gap-2">
          <div className="text-[14px] font-semibold">Decisions</div>
          {!job?.decisions?.length ? <p className="text-[12.5px] text-muted-foreground">Each play appears here with its tile and the model's confidence.</p> :
            <ul className="space-y-1 text-[12.5px]">{[...job.decisions].reverse().slice(0, 10).map((d, i) => (
              <li key={i} className="flex justify-between gap-2"><span className={d.seat === 0 ? "text-info" : "text-destructive"}>{d.seat === 0 ? "Us" : "Them"} · {d.card.replace(/_/g, " ")}</span>
                <span className="tabular text-muted-foreground">({d.x},{d.y}){d.confidence != null ? ` · ${Math.round(d.confidence * 100)}%` : ""}</span></li>))}</ul>}
        </Panel>
      </div>
    </div>
  )
}

function fmt(v: number | null | undefined, d = 2) { return v == null ? "–" : v.toFixed(d) }

export function FidelityGrid({ f }: { f: Fidelity | null | undefined }) {
  const rows: [string, string][] = [
    ["Frames compared", f ? String(f.frames) : "–"],
    ["Enemy elixir error", f ? `${fmt(f.enemy_elixir_abs)} elixir` : "–"],
    ["Own elixir error", f ? `${fmt(f.own_elixir_abs)} elixir` : "–"],
    ["Tower life error", f ? fmt(f.tower_abs, 3) : "–"],
    ["Units found", f?.unit_recall != null ? `${Math.round(f.unit_recall * 100)}%` : "–"],
    ["Position error", f ? `${fmt(f.position_err_tiles)} tiles` : "–"],
  ]
  return <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[12.5px]">{rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="tabular text-right">{v}</dd></div>)}</dl>
}

export function StatePanel({ state }: { state: { truth: UState; seat: UState; fidelity: Fidelity; observe_ms: number } | null }) {
  return (
    <Panel className="gap-3">
      <div className="flex items-center justify-between"><div className="text-[14px] font-semibold">Unified Game State</div>
        {state && <span className="text-[11.5px] text-muted-foreground tabular">{state.observe_ms.toFixed(1)} ms</span>}</div>
      {!state ? <p className="text-[12.5px] text-muted-foreground">While a battle runs, the Game Observer (CRForge's full state) and the seat view a model gets are shown side by side.</p> : <>
        <table className="w-full text-[12.5px]">
          <thead><tr className="text-muted-foreground"><th className="text-left font-medium" /><th className="text-right font-medium">Observer</th><th className="text-right font-medium">Seat view</th></tr></thead>
          <tbody>
            <tr><td className="text-muted-foreground">Our elixir</td><td className="text-right tabular">{fmt(state.truth.elixir.own.value, 1)}</td><td className="text-right tabular">{fmt(state.seat.elixir.own.value, 1)}</td></tr>
            <tr><td className="text-muted-foreground">Enemy elixir</td><td className="text-right tabular">{fmt(state.truth.elixir.enemy.value, 1)}</td><td className="text-right tabular">{fmt(state.seat.elixir.enemy.value, 1)} <span className="text-muted-foreground">({state.seat.elixir.enemy.kind})</span></td></tr>
            <tr><td className="text-muted-foreground">Enemy hand</td><td className="text-right">{state.truth.hand.enemy?.length ?? 0} cards</td><td className="text-right text-muted-foreground">{state.seat.hand.enemy_known}</td></tr>
            <tr><td className="text-muted-foreground">Units</td><td className="text-right tabular">{state.truth.units.length}</td><td className="text-right tabular">{state.seat.units.length}</td></tr>
          </tbody>
        </table>
        <div className="border-t pt-2"><div className="pb-1 text-[12px] font-medium">Seat view against the observer</div><FidelityGrid f={state.fidelity} /></div>
      </>}
    </Panel>
  )
}
