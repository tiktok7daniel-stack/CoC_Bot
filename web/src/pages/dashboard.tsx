import { ArrowRight, Bot, CircleCheck, CircleAlert, Layers, MonitorSmartphone, Play as PlayIcon, Server } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Section, Stat, ErrorState, Loading, Pill, EvidenceLabel, Empty } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { useCall } from "@/lib/use-call"
import type { HistoryRow, Totals } from "@/lib/types"
import type { PageKey } from "@/lib/nav"

type Dash = {
  cards: { version: string; checked_against: string; playable: number }
  decks: number; matrix: Record<string, number>; history: Totals; recent: HistoryRow[]
  models_ready: number; models: number; evidence: Record<string, number>
}

export default function Dashboard({ go }: { go: (p: PageKey) => void }) {
  const { data, error, loading, reload } = useCall<Dash>("dashboard")
  const supported = data ? (data.matrix["Fully Supported"] ?? 0) + (data.matrix["Experimentally Supported"] ?? 0) : null
  return (
    <div className="space-y-8">
      <PageHeader title="Home" description="Set up a session in four steps, then start. Everything runs on this PC from what the screen shows." />
      <Readiness go={go} />
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={2} /> : data && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Sessions recorded" value={data.history.sessions} hint={`${data.history.with_result} with a read result`} />
            <Stat label="Win rate" value={data.history.win_rate == null ? null : data.history.win_rate * 100} suffix="%"
              hint={data.history.with_result ? `${data.history.wins}W · ${data.history.losses}L · ${data.history.draws}D` : "no result screen read yet"} />
            <Stat label="Decks a model plays" value={supported} hint={`of ${data.decks} in the library`} />
            <Stat label="Models ready" value={data.models_ready} hint={`of ${data.models} installed`} />
          </div>
          <div className="grid gap-6 xl:grid-cols-[1.6fr_1fr]">
            <Section title="Recent sessions" actions={<Button variant="ghost" size="sm" onClick={() => go("history")}>All history <ArrowRight /></Button>}>
              {data.recent.length === 0 ? <Empty title="No session yet">Start a session from Play; it appears here.</Empty> : (
                <Panel className="p-0">
                  <ul className="divide-y">
                    {data.recent.map((r) => (
                      <li key={r.id} className="flex items-center gap-3 px-4 py-2.5 text-[13px]">
                        <span className="w-32 shrink-0 tabular text-muted-foreground">{r.started_text}</span>
                        <span className="min-w-0 flex-1 truncate">{r.model ?? "–"} <span className="text-muted-foreground">· {r.deck ?? "no deck"}</span></span>
                        <Pill tone={r.result === "win" ? "good" : r.result === "loss" ? "bad" : "idle"}>{r.result === "unknown" ? "no result" : r.result}</Pill>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}
            </Section>
            <Section title="What is proven" actions={<Button variant="ghost" size="sm" onClick={() => go("knowledge")}>Knowledge <ArrowRight /></Button>}>
              <Panel className="space-y-2.5">
                {Object.entries(data.evidence).map(([label, n]) => (
                  <div key={label} className="flex items-center justify-between"><EvidenceLabel label={label} /><span className="tabular text-[13px] font-medium">{n}</span></div>
                ))}
                <p className="pt-1 text-[12px] text-muted-foreground">Card data {data.cards.version}, checked against {data.cards.checked_against}: {data.cards.playable} playable cards.</p>
              </Panel>
            </Section>
          </div>
        </>
      )}
    </div>
  )
}

function Readiness({ go }: { go: (p: PageKey) => void }) {
  const { state, app } = useApp()
  const deck = state?.decks.find((d) => d.index === state.deck_index)
  const steps: { icon: ReactNode; title: string; value: string; ok: boolean; fix: () => void; fixText: string }[] = [
    { icon: <Bot />, title: "AI model", value: state?.model ?? "Not chosen", ok: Boolean(state?.model) && !state?.model_problem,
      fix: () => go("play"), fixText: state?.model_problem || "Choose" },
    { icon: <Layers />, title: "Deck", value: deck?.name ?? "Not chosen", ok: Boolean(deck && deck.cards.length === 8), fix: () => go("play"), fixText: "Choose" },
    { icon: <MonitorSmartphone />, title: "Emulator", value: state?.device ? `${state.device.emulator} #${state.device.index}` : "Not chosen", ok: Boolean(state?.device), fix: () => go("device"), fixText: "Choose" },
    { icon: <Server />, title: "Bot service", value: state ? (state.server_online ? "Online" : "Offline") : "–", ok: Boolean(state?.server_online), fix: () => go("device"), fixText: "Check" },
  ]
  const ready = app && steps.every((s) => s.ok)
  return (
    <Panel className="gap-5 p-0">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
        <div>
          <div className="text-[15px] font-semibold">{!app ? "Open the app to play" : ready ? "Ready to play" : "Finish setting up"}</div>
          <div className="text-[12.5px] text-muted-foreground">{!app ? "This preview shows the real data; play needs Clash Farmer Ultimate running." : state?.start_reason || state?.status || "Start opens Play with these choices."}</div>
        </div>
        <Button size="lg" className="h-10 px-5" disabled={!app} onClick={() => go("play")}>
          <PlayIcon className="fill-current" /> {ready ? "Go to Play" : "Set up"}
        </Button>
      </div>
      <ol className="grid gap-px overflow-hidden rounded-b-xl bg-border sm:grid-cols-2 lg:grid-cols-4">
        {steps.map((s, i) => (
          <li key={s.title} className="flex items-start gap-3 bg-card px-5 py-4">
            <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-muted text-[12px] font-semibold tabular text-muted-foreground">{i + 1}</span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 text-[12px] font-medium text-muted-foreground">
                {s.title}
                {app && state && (s.ok ? <CircleCheck className="size-3.5 text-success" aria-label="done" /> : <CircleAlert className="size-3.5 text-warning" aria-label="to do" />)}
              </div>
              <div className="mt-0.5 truncate text-[13.5px] font-medium" title={s.value}>{app ? s.value : "–"}</div>
              {app && state && !s.ok && <button type="button" onClick={s.fix} className="mt-1 text-[12px] font-medium text-primary hover:underline">{s.fixText}</button>}
            </div>
          </li>
        ))}
      </ol>
    </Panel>
  )
}
