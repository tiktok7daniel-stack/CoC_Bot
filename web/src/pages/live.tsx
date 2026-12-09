import { ExternalLink, Radar } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Stat, Dot, Empty, Section } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { SessionStatus } from "@/components/cf/session-status"
import { call } from "@/lib/bridge"
import type { PageKey } from "@/lib/nav"

export default function Live({ go }: { go: (p: PageKey) => void }) {
  const { state, app } = useApp()
  if (!app) return (
    <div className="space-y-6">
      <PageHeader title="Live" description="What the model sees and decides, while it plays or watches." />
      <Empty icon={<Radar />} title="Live data comes from the running app">Start Crownlab and press Watch or Start in Play.</Empty>
    </div>
  )
  const busy = Boolean(state?.running || state?.analyzing)
  return (
    <div className="space-y-6">
      <SessionStatus />
      <PageHeader title="Live" description="What the model sees and decides, refreshed every second. The full picture with boxes, units and elixir is in the live view."
        actions={<Button variant="outline" onClick={() => call("open_workbench", "live")}><ExternalLink /> Live view</Button>} />
      <Panel className="flex-row items-center gap-3">
        <Dot tone={state?.running ? "good" : state?.analyzing ? "info" : "idle"} pulse={busy} />
        <span className="text-[14px] font-medium">{state?.running ? "Playing" : state?.analyzing ? "Watching (no taps)" : "Not running"}</span>
        <span className="truncate text-[13px] text-muted-foreground">{state?.model ?? ""}</span>
        {!busy && <Button size="sm" className="ml-auto" onClick={() => go("play")}>Go to Play</Button>}
      </Panel>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Answers per second" value={state?.fps ?? null} decimals={1} />
        <Stat label="Inference p50" value={state?.inference?.p50 ?? null} decimals={1} suffix="ms" hint={state?.inference ? `${state.inference.n} answers` : "no answers yet"} />
        <Stat label="Inference p95" value={state?.inference?.p95 ?? null} decimals={1} suffix="ms" />
        <Stat label="Inference p99" value={state?.inference?.p99 ?? null} decimals={1} suffix="ms" />
      </div>
      <Section title="Latest decision">
        <Panel><div className="font-mono text-[12.5px] leading-relaxed">{state?.decision || "No decision yet."}</div>
          {state?.status && <div className="mt-2 text-[12.5px] text-muted-foreground">{state.status}</div>}</Panel>
      </Section>
    </div>
  )
}
