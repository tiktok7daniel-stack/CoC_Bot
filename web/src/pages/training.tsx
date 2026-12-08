import { toast } from "sonner"
import { Eye, Swords, Stethoscope, ExternalLink, Play as PlayIcon, Square } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import { Panel, PageHeader, Pill, Dot, ErrorState, Loading, Section, Empty } from "@/components/cf/kit"
import { DataTable, type Col } from "@/components/cf/data-table"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import { useEffect } from "react"

type Training = {
  eyes: { running: boolean; stage: string | null; note: string | null; base_map50: number | null; new_map50: number | null; used: boolean | null; finished: number | null; error: string | null; data: Record<string, number> }
  selfplay: { running: boolean; iteration: number | null; answers: number | null; accepted: number | null; last_score: number | null; t: number | null }
  health: { ok: boolean | null; t: number | null; items: { name: string; value: string; state: string }[] }
  checkpoints: { model: string; iteration: number; deck: string[]; engine: string; data_version: string; licence: string; created: string | null; path: string | null }[]
}
const ago = (t?: number | null) => {
  if (!t) return "never"
  const s = Date.now() / 1000 - t
  return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 172800 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`
}

const PART: Record<string, string> = {
  onnxruntime: "ONNX Runtime", eyes_device: "Vision device", big_eyes: "Main detector", fast_eyes: "Fast detector", small_eyes: "Unit detector",
}

export default function Training() {
  const { data, error, loading, reload } = useCall<Training>("training")
  const { app } = useApp()
  useEffect(() => { const id = setInterval(reload, 4000); return () => clearInterval(id) }, [reload])
  const act = async (name: string) => {
    try { await call(name); toast.success("Done"); reload() } catch (e) { toast.error((e as Error).message) }
  }
  if (error) return <ErrorState error={error} retry={reload} />
  if (loading && !data) return <Loading rows={6} />
  if (!data) return null
  const cols: Col<Training["checkpoints"][number]>[] = [
    { accessorKey: "model", header: "Model" },
    { accessorKey: "iteration", header: "Iteration", cell: (c) => <span className="tabular">{c.getValue() as number}</span> },
    { id: "deck", header: "Deck", accessorFn: (r) => r.deck?.join(", "), cell: (c) => <span className="line-clamp-1 max-w-[360px]" title={c.getValue() as string}>{c.getValue() as string}</span> },
    { accessorKey: "engine", header: "Engine" },
    { accessorKey: "data_version", header: "Game data" },
  ]
  return (
    <div className="space-y-6">
      <PageHeader title="Training Lab" description="Teach the eyes and the play, resume where training stopped, and check every part. Nothing replaces a working model unless it measures better."
        actions={<Button variant="outline" disabled={!app} onClick={() => call("open_workbench", "training")}><ExternalLink /> Full Training Lab</Button>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <Job icon={<Eye />} title="Eyes (unit detector)" running={data.eyes.running}
          status={data.eyes.error ? <span className="text-destructive">{data.eyes.error}</span> : `${data.eyes.stage ?? "never run"}${data.eyes.note ? ` · ${data.eyes.note}` : ""}`}
          detail={data.eyes.base_map50 != null && data.eyes.new_map50 != null ? (
            <div className="space-y-1.5">
              <div className="flex justify-between text-[12.5px]"><span className="text-muted-foreground">Accuracy (mAP50)</span><span className="tabular font-medium">{(data.eyes.base_map50 * 100).toFixed(1)}% → {(data.eyes.new_map50 * 100).toFixed(1)}%</span></div>
              <Progress value={data.eyes.new_map50 * 100} aria-label="New accuracy" />
              <div className="text-[12px] text-muted-foreground">{data.eyes.used ? "New detector in use" : "Old detector kept (the new one was not better)"} · {ago(data.eyes.finished)}</div>
            </div>) : null}
          actions={data.eyes.running ? <Button variant="outline" size="sm" disabled={!app} onClick={() => act("stop_eyes")}><Square /> Stop</Button>
            : <Button size="sm" disabled={!app} onClick={() => act("train_eyes")}><PlayIcon className="fill-current" /> Train</Button>} />
        <Job icon={<Swords />} title="Play (self-play)" running={data.selfplay.running}
          status={data.selfplay.iteration != null ? `Round ${data.selfplay.iteration} · ${ago(data.selfplay.t)}` : "Never run"}
          detail={data.selfplay.iteration != null ? (
            <div className="grid grid-cols-3 gap-2 text-center">
              <Mini label="Answers" value={(data.selfplay.answers ?? 0).toLocaleString()} />
              <Mini label="Versions kept" value={String(data.selfplay.accepted ?? 0)} />
              <Mini label="Last score" value={data.selfplay.last_score != null ? `${Math.round(data.selfplay.last_score * 100)}%` : "–"} />
            </div>) : <p className="text-[12.5px] text-muted-foreground">Pick a deck with Train in Decks, then start here.</p>}
          actions={data.selfplay.running ? <Button variant="outline" size="sm" disabled={!app} onClick={() => act("stop_self")}><Square /> Stop</Button>
            : <Button size="sm" disabled={!app} onClick={() => act("train_self")}><PlayIcon className="fill-current" /> Train</Button>} />
        <Job icon={<Stethoscope />} title="Health check" running={false}
          status={data.health.t ? `${data.health.ok ? "All parts work" : "Some parts need attention"} · ${ago(data.health.t)}` : "Never run"}
          detail={data.health.items.length ? (
            <ul className="space-y-1">{data.health.items.slice(0, 5).map((i) => (
              <li key={i.name} className="flex items-center gap-2 text-[12.5px]"><Dot tone={i.state === "ok" ? "good" : i.state === "bad" ? "bad" : "warn"} /><span className="truncate">{PART[i.name] ?? i.name.replace(/_/g, " ")}</span><span className="ml-auto truncate text-muted-foreground">{i.value}</span></li>
            ))}</ul>) : null}
          actions={<Button size="sm" variant="outline" disabled={!app} onClick={() => act("run_health")}><PlayIcon /> Run check</Button>} />
      </div>
      <Section title="Checkpoints" description="Saved training runs. Training resumes from the newest one of its deck.">
        {data.checkpoints.length ? <DataTable data={data.checkpoints} columns={cols} /> : <Empty title="No checkpoint yet">A training run saves one at each step.</Empty>}
      </Section>
    </div>
  )
}

function Job({ icon, title, running, status, detail, actions }: { icon: ReactNode; title: string; running: boolean; status: ReactNode; detail: ReactNode; actions: ReactNode }) {
  return (
    <Panel className="gap-4">
      <div className="flex items-center gap-3">
        <div className="flex size-9 items-center justify-center rounded-lg bg-muted text-foreground [&_svg]:size-[18px]">{icon}</div>
        <div className="min-w-0 flex-1"><div className="text-[14px] font-semibold">{title}</div>
          <div className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground"><Dot tone={running ? "good" : "idle"} pulse={running} /><span className="truncate">{running ? "Running" : status}</span></div></div>
        {running && <Pill tone="good">Running</Pill>}
      </div>
      <div className="min-h-[60px]">{detail}</div>
      <div className="flex justify-end gap-2 border-t pt-3">{actions}</div>
    </Panel>
  )
}

function Mini({ label, value }: { label: string; value: string }) {
  return <div className="rounded-lg bg-muted/60 px-2 py-2"><div className="text-[15px] font-semibold tabular">{value}</div><div className="text-[11px] text-muted-foreground">{label}</div></div>
}
