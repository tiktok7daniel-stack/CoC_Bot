import { ExternalLink, FlaskConical, Target, Users } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Pill, EvidenceLabel, ErrorState, Loading, Section, Stat } from "@/components/cf/kit"
import { DataTable, type Col } from "@/components/cf/data-table"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"

type Row = { id: string; cards: string[] | null; crforge: string; why: string; battles: number; faults: number; battle_s: number[]; ticks: number }
type Eval = { file: string; what: string; label: string; scope: string; script: string; summary: Record<string, unknown> }
type Sim = { crforge_available: boolean; firstlight_available: boolean; meta_eval: { what: string; playable: number; not_playable: number; ran: number; faults: number; seconds: number }; meta_rows: Row[]; evaluations: Eval[] }

const cols: Col<Row>[] = [
  { id: "cards", header: "Deck", accessorFn: (r) => (r.cards ?? []).join(", "), cell: (c) => <span className="line-clamp-1 max-w-[520px]" title={c.getValue() as string}>{c.getValue() as string}</span> },
  { accessorKey: "crforge", header: "CRForge", cell: (c) => <Pill tone={c.getValue() === "playable" ? "good" : "bad"}>{c.getValue() as string}</Pill> },
  { accessorKey: "faults", header: "Faults", cell: (c) => <span className="tabular">{c.getValue() as number}</span> },
  { id: "time", header: "Battle time", accessorFn: (r) => r.battle_s?.[0] ?? null, cell: (c) => <span className="tabular">{c.getValue() != null ? `${c.getValue()} s` : "–"}</span> },
]

export default function Simulation() {
  const { data, error, loading, reload } = useCall<Sim>("simulation")
  const { app } = useApp()
  if (error) return <ErrorState error={error} retry={reload} />
  if (loading && !data) return <Loading rows={6} />
  if (!data) return null
  const proj = data.evaluations.find((e) => e.file === "projectile_eval.json")
  const opp = data.evaluations.find((e) => e.file === "opponent_eval.json")
  const ps = proj?.summary as Record<string, { n: number; top1: number; top2: number }> | undefined
  const os = opp?.summary as Record<string, { precision_combined: number; precision_pro_json: number; archetype_top1: number }> | undefined
  return (
    <div className="space-y-6">
      <PageHeader title="Simulation" description="CRForge plays decks and models against each other at full speed, on this PC. Results here are simulator results, not live ones."
        actions={<Button variant="outline" disabled={!app} onClick={() => call("open_workbench", "simulation")}><ExternalLink /> CRForge & FirstLight lab</Button>} />
      <div className="flex flex-wrap gap-2">
        <Pill tone={data.crforge_available ? "good" : "warn"}><FlaskConical className="size-3.5" />CRForge {data.crforge_available ? "installed" : "not found"}</Pill>
        <Pill tone={data.firstlight_available ? "good" : "warn"}>FirstLight {data.firstlight_available ? "installed" : "not found"}</Pill>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Meta decks CRForge plays" value={data.meta_eval.playable} hint={`of ${data.meta_eval.ran} tried`} tone="good" />
        <Stat label="Faults" value={data.meta_eval.faults} tone={data.meta_eval.faults ? "bad" : "good"} hint="engine errors in those battles" />
        <Stat label="Run time" value={data.meta_eval.seconds} decimals={1} suffix="s" hint="one battle per deck" />
        <Stat label="Not playable" value={data.meta_eval.not_playable} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        {proj && ps && (
          <Panel className="gap-3">
            <div className="flex items-center gap-2"><Target className="size-4 text-muted-foreground" /><span className="text-[14px] font-semibold">Projectile landing</span><span className="ml-auto"><EvidenceLabel label={proj.label} /></span></div>
            <p className="text-[12.5px] text-muted-foreground">{proj.scope}. Share of throws whose landing spot is the first guess:</p>
            <div className="grid grid-cols-4 gap-2 text-center">
              {(["normal", "deep", "side", "short"] as const).filter((k) => ps[k]).map((k) => (
                <div key={k} className="rounded-lg bg-muted/60 py-2"><div className="text-[16px] font-semibold tabular">{Math.round(ps[k].top1 * 100)}%</div><div className="text-[11px] capitalize text-muted-foreground">{k} · n={ps[k].n}</div></div>
              ))}
            </div>
            <p className="text-[12px] text-muted-foreground">Runs in shadow: guesses are logged, never played.</p>
          </Panel>
        )}
        {opp && os && (
          <Panel className="gap-3">
            <div className="flex items-center gap-2"><Users className="size-4 text-muted-foreground" /><span className="text-[14px] font-semibold">Opponent deck guess</span><span className="ml-auto"><EvidenceLabel label={opp.label} /></span></div>
            <p className="text-[12.5px] text-muted-foreground">{opp.scope}. Hidden cards named right after seeing 2 / 3 / 4 / 5 cards:</p>
            <div className="grid grid-cols-4 gap-2 text-center">
              {[2, 3, 4, 5].filter((n) => os[`seen_${n}`]).map((n) => (
                <div key={n} className="rounded-lg bg-muted/60 py-2"><div className="text-[16px] font-semibold tabular">{Math.round(os[`seen_${n}`].precision_combined * 100)}%</div><div className="text-[11px] text-muted-foreground">after {n} · was {Math.round(os[`seen_${n}`].precision_pro_json * 100)}%</div></div>
              ))}
            </div>
            <p className="text-[12px] text-muted-foreground">Runs in shadow: shown and logged, never played.</p>
          </Panel>
        )}
      </div>
      <Section title="Meta decks in CRForge" description={data.meta_eval.what}>
        <DataTable data={data.meta_rows} columns={cols} maxHeight={460} rowKey={(r) => r.id} />
      </Section>
    </div>
  )
}
