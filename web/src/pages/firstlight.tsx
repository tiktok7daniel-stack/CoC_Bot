// FirstLight inside Crownlab: its released models (FirstLight V4, Everlight, RoyaleFish), battles and evaluation on
// CRForge, training (imitation-learned start + PPO self-play, frozen rival, league) with save / resume, checkpoints,
// comparisons and replays. FirstLight's own logic and model inputs/outputs are kept: they run in firstlight_sim, which
// translates CRForge's seat view into FirstLight's contracts. No external window.
import { useState } from "react"
import { Brain, Dumbbell, FlaskConical, History, Swords } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { DataTable, type Col } from "@/components/cf/data-table"
import { Empty, ErrorState, Loading, PageHeader, Panel, Pill, Section, Seg } from "@/components/cf/kit"
import { ReadinessTable } from "@/components/cf/readiness"
import { JobStatus, type SimOptions } from "@/components/cf/sim-runner"
import { CRForgeWindow } from "@/components/cf/crforge-window"
import { useCall } from "@/lib/use-call"
import { useJob } from "@/lib/use-job"
import type { PageProps } from "@/lib/nav"

const FAMILIES = new Set(["FirstLight V4", "Everlight", "RoyaleFish"])
type Ck = { name: string; run: string; model: string; iteration: number; deck: string; engine: string; data_version: string; licence: string; created: string; evaluation: { games?: number; win_rate?: number; win_rate_95?: number[] } | null; path: string; goes_on: boolean; comparison: unknown }
let tabKept = "models"

const ckCols: Col<Ck>[] = [
  { accessorKey: "name", header: "Checkpoint", cell: (c) => <span className="font-medium">{c.getValue() as string}</span> },
  { accessorKey: "model", header: "From" },
  { accessorKey: "iteration", header: "Round", cell: (c) => <span className="tabular">{c.getValue() as number}</span> },
  { accessorKey: "deck", header: "Deck" },
  { id: "eval", header: "Evaluation", accessorFn: (r) => r.evaluation?.win_rate ?? null, cell: (c) => {
    const e = c.row.original.evaluation
    return e?.games ? <span className="tabular">{Math.round((e.win_rate ?? 0) * 100)}% of {e.games} <span className="text-muted-foreground">[{e.win_rate_95?.map((x) => Math.round(x * 100)).join("–")}%]</span></span> : <span className="text-muted-foreground">not evaluated</span>
  } },
  { accessorKey: "goes_on", header: "Resume", cell: (c) => <Pill tone={c.getValue() ? "good" : "idle"}>{c.getValue() ? "can resume" : "final"}</Pill> },
  { accessorKey: "created", header: "Made" },
]

export default function FirstLight(_: PageProps) {
  const [tab, setTab] = useState(tabKept)
  const pick = (t: string) => { tabKept = t; setTab(t) }
  return (
    <div className="space-y-5">
      <PageHeader title="FirstLight" description="FirstLight V4, Everlight and RoyaleFish models: battles, evaluation, training and checkpoints, on CRForge inside Crownlab. Simulator results are not live results." />
      <Seg label="FirstLight sections" value={tab} set={pick} items={[
        { k: "models", n: "Models" }, { k: "battle", n: "Battles & evaluation" }, { k: "train", n: "Training" },
        { k: "results", n: "Checkpoints & results" }, { k: "replays", n: "Replays" }]} />
      {tab === "models" && <Models />}
      {tab === "battle" && <CRForgeWindow section="firstlight" defaults={{ seat0: "everlight", seat1: "general" }} />}
      {tab === "train" && <Training />}
      {tab === "results" && <Results />}
      {tab === "replays" && <Replays section="firstlight-replay" />}
    </div>
  )
}

function Models() {
  return (
    <div className="space-y-5">
      <Section title="Models and what they need" description="Weights are checked against the pinned SHA-256 of each release. RoyaleFish's licence allows the simulator only.">
        <ReadinessTable filter={(m) => FAMILIES.has(m.family)} title="FirstLight models" />
      </Section>
      <div className="grid gap-3 md:grid-cols-3">
        <Panel className="gap-1.5"><div className="flex items-center gap-2 text-[14px] font-semibold"><Brain className="size-4" />Decision engine</div>
          <p className="text-[12.5px] text-muted-foreground">FirstLight reads the seat view (hand, elixir, units, towers, enemy plays seen) through its own contracts and answers a card and a tile, or wait. The same model files, unchanged.</p></Panel>
        <Panel className="gap-1.5"><div className="flex items-center gap-2 text-[14px] font-semibold"><Swords className="size-4" />Engine</div>
          <p className="text-[12.5px] text-muted-foreground">CRForge is the simulator FirstLight plays on here (Battles tab). FirstLight's own Tkinter window is not used.</p></Panel>
        <Panel className="gap-1.5"><div className="flex items-center gap-2 text-[14px] font-semibold"><Dumbbell className="size-4" />Training</div>
          <p className="text-[12.5px] text-muted-foreground">PPO self-play from an imitation-learned start (IL, Active IL, General), against itself, a frozen copy, a mix or a league. Saved each round; resumable.</p></Panel>
      </div>
    </div>
  )
}

function Training() {
  const opts = useCall<SimOptions>("sim_options")
  const { job, error, live, start, stop, log } = useJob("firstlight-train")
  const [o, setO] = useState({ run: "", policy: "everlight", mode: "mix", deck: "hog", opponent_deck: "hog", iterations: "1", minutes: "10", resume: false })
  if (opts.error) return <ErrorState error={opts.error} retry={opts.reload} />
  if (!opts.data) return <Loading rows={4} />
  const fl = opts.data.policies.filter((p) => p.firstlight || p.key === "board")
  const set = (k: string) => (v: string | boolean) => setO((s) => ({ ...s, [k]: v }))
  const rounds = log.filter((e) => ["iteration", "progress", "status", "training", "comparison", "skipped", "memory"].includes(e.event)).slice(-10)
  return (
    <div className="grid gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
      <Panel className="gap-3">
        <div className="text-[14px] font-semibold">New training run</div>
        <p className="text-[12px] text-muted-foreground">Ready, not started: nothing trains until you press Start. Short runs by default (1 round, 10 minutes at most). Trained models are saved as new checkpoints; the released weights are never changed.</p>
        <div className="grid gap-1.5"><Label htmlFor="fl-run" className="text-[12px] text-muted-foreground">Run name</Label>
          <Input id="fl-run" className="h-9" placeholder="letters, digits, - and _" value={o.run} onChange={(e) => set("run")(e.target.value)} /></div>
        <div className="grid gap-1.5"><Label className="text-[12px] text-muted-foreground">Start from</Label>
          <Select value={o.policy} onValueChange={set("policy")}><SelectTrigger className="h-9 w-full" aria-label="Start from"><SelectValue /></SelectTrigger>
            <SelectContent>{fl.map((p) => <SelectItem key={p.key} value={p.key} disabled={Boolean(p.why)}>{p.name}</SelectItem>)}</SelectContent></Select></div>
        <div className="grid gap-1.5"><Label className="text-[12px] text-muted-foreground">Opponents</Label>
          <Seg label="Training mode" value={o.mode} set={set("mode")} items={[{ k: "self", n: "Self-play" }, { k: "frozen", n: "Frozen" }, { k: "mix", n: "Mix" }, { k: "league", n: "League" }]} /></div>
        <div className="grid gap-1.5"><Label className="text-[12px] text-muted-foreground">Deck</Label>
          <Select value={o.deck} onValueChange={set("deck")}><SelectTrigger className="h-9 w-full" aria-label="Deck"><SelectValue /></SelectTrigger>
            <SelectContent>{opts.data.decks.map((d) => <SelectItem key={d.key} value={d.key}>{d.name}</SelectItem>)}</SelectContent></Select></div>
        <div className="grid grid-cols-2 gap-2">
          <div className="grid gap-1.5"><Label htmlFor="fl-it" className="text-[12px] text-muted-foreground">Rounds</Label><Input id="fl-it" className="h-9" type="number" min={1} value={o.iterations} onChange={(e) => set("iterations")(e.target.value)} /></div>
          <div className="grid gap-1.5"><Label htmlFor="fl-min" className="text-[12px] text-muted-foreground">Minutes at most</Label><Input id="fl-min" className="h-9" type="number" min={1} value={o.minutes} onChange={(e) => set("minutes")(e.target.value)} /></div>
        </div>
        <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={o.resume} onChange={(e) => set("resume")(e.target.checked)} /> Resume this run</label>
        <div className="flex gap-2">
          {!live ? <Button disabled={!o.run} onClick={() => start("train", { ...o, iterations: Number(o.iterations), minutes: Number(o.minutes), opponent_deck: o.deck, speed: 0 }, `train ${o.run}`)}>Start training</Button>
            : <Button variant="destructive" onClick={stop}>Stop (keeps the last saved round)</Button>}
        </div>
        <JobStatus job={job} />
        {error && <p className="text-[12px] text-destructive">{error.message}</p>}
        {job?.error && <p className="break-words text-[12px] text-destructive">{job.error}</p>}
      </Panel>
      <Panel className="gap-3">
        <div className="text-[14px] font-semibold">Progress</div>
        {!job ? <Empty icon={<Dumbbell />} title="No training run">Settings are kept here; a run's rounds, evaluations and saved checkpoints appear as they happen.</Empty> : <>
          <div className="text-[12.5px] text-muted-foreground break-all">Log: {job.log}</div>
          {rounds.length ? <ul className="space-y-1 text-[12.5px]">{rounds.map((e) => <li key={e.seq} className="tabular">{e.event} · {JSON.stringify(Object.fromEntries(Object.entries(e).filter(([k]) => !["seq", "event"].includes(k)))).slice(0, 180)}</li>)}</ul>
            : <p className="text-[12.5px] text-muted-foreground">Waiting for the first round…</p>}
        </>}
      </Panel>
    </div>
  )
}

function Results() {
  const r = useCall<Ck[]>("sim_checkpoints")
  if (r.error) return <ErrorState error={r.error} retry={r.reload} />
  if (!r.data) return <Loading rows={4} />
  if (!r.data.length) return <Empty icon={<FlaskConical />} title="No trained checkpoints yet">A training run saves one checkpoint per round, with its evaluation against the weights it started from.</Empty>
  return <DataTable columns={ckCols} data={r.data} rowKey={(c) => c.path} />
}

export function Replays({ section }: { section: string }) {
  const opts = useCall<SimOptions>("sim_options")
  const { job, live, start, stop } = useJob(section)
  const [file, setFile] = useState("")
  if (opts.error) return <ErrorState error={opts.error} retry={opts.reload} />
  if (!opts.data) return <Loading rows={4} />
  if (!opts.data.replays.length) return <Empty icon={<History />} title="No simulator replays yet">Every finished battle is saved and can be played again here, exactly.</Empty>
  return (
    <div className="grid gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
      <Panel className="gap-3">
        <div className="text-[14px] font-semibold">Play a battle again</div>
        <Select value={file} onValueChange={setFile}><SelectTrigger className="h-9 w-full" aria-label="Replay"><SelectValue placeholder="Choose a replay" /></SelectTrigger>
          <SelectContent>{opts.data.replays.map((r) => <SelectItem key={r.path} value={r.path}>{r.name}</SelectItem>)}</SelectContent></Select>
        <div className="flex gap-2">{!live ? <Button disabled={!file} onClick={() => start("replay", { file, speed: 2, observe: true }, "replay")}>Play replay</Button> : <Button variant="destructive" onClick={stop}>Stop</Button>}</div>
        <JobStatus job={job} />
        {job?.result && <p className="text-[12.5px]">Same result as recorded: <b>{String((job.result as { same_as_recorded?: boolean }).same_as_recorded ?? "–")}</b></p>}
      </Panel>
      <Panel className="gap-2">
        <div className="text-[14px] font-semibold">Result</div>
        {!job ? <p className="text-[12.5px] text-muted-foreground">The battle is played again in the engine it was recorded on; its result is checked against the recording. To watch a battle, use CRForge's own window (Battles tab).</p>
          : <p className="text-[12.5px]">{job.frame ? `${job.frame.seconds.toFixed(1)} s · tick ${job.frame.tick}` : "–"}{job.result ? ` · winner ${String((job.result as { winner?: number }).winner ?? "–")}` : ""}</p>}
      </Panel>
    </div>
  )
}
