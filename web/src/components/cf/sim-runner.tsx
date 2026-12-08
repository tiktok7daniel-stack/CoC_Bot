// Pieces of simulator jobs shown in the FirstLight and CRForge sections: a job's status, the Game Observer beside the
// seat view (Unified Game State) and the fidelity grid. Battles are watched in CRForge's own window (crforge-window.tsx);
// the earlier redrawn battle view is kept in web/archive.
import { Panel, Pill, type Tone } from "@/components/cf/kit"
import type { JobView, UState, Fidelity } from "@/lib/use-job"

export type SimOptions = {
  engines: string[]; primary: string
  policies: { key: string; name: string; firstlight: boolean; hog_only?: boolean; why: string }[]
  decks: { key: string; name: string; cards: string[] }[]
  replays: { path: string; name: string }[]
}

const STATUS: Record<string, Tone> = { running: "good", starting: "info", stopping: "warn", finished: "idle", failed: "bad", stopped: "idle" }
export function JobStatus({ job }: { job: JobView | null }) {
  if (!job) return <Pill>Nothing running</Pill>
  return <Pill tone={STATUS[job.status] ?? "idle"}>{job.title || job.kind} · {job.status}</Pill>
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
