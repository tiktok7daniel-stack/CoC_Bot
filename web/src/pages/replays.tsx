import { toast } from "sonner"
import { Film, FileCheck2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Pill, ErrorState, Loading, Empty } from "@/components/cf/kit"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"

type Pattern = { kind: string; sessions: string[]; events: number; models: string[]; decks: string[]; hint: string }
type Replays = { patterns: Pattern[]; cases: string[]; folder: string }

export default function Replays() {
  const { data, error, loading, reload } = useCall<Replays>("replays")
  const sessions = useCall<{ name: string; folder: string; actions: { action_id: string; lifecycle: string; card: string; frame: number; model: string; why: string; evidence?: unknown }[] }[]>("session_replays")
  return (
    <div className="space-y-6">
      <PageHeader title="Replays" description="Problems that come back across sessions. Turn one into a test case: it is saved for review; the app never changes itself." />
      {sessions.error && <ErrorState error={sessions.error} retry={sessions.reload} />}
      {sessions.data?.map(s => <Panel key={s.name} className="gap-2">
        <div className="text-sm font-semibold">{s.name}</div>
        <p className="break-all text-xs text-muted-foreground">{s.folder}</p>
        {s.actions.length === 0 && <p className="text-xs">Capture-only session; no control actions.</p>}
        {s.actions.slice(-40).map((a, i) => <div key={`${a.action_id}-${i}`} className="break-all border-t pt-2 font-mono text-xs">
          {a.lifecycle} · {a.card} · {a.model} · frame {a.frame} · {a.action_id}
          {a.why && <div>{a.why}</div>}{a.evidence != null && <div>{JSON.stringify(a.evidence)}</div>}
        </div>)}
      </Panel>)}
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={4} /> : data && (
        <>
          {data.patterns.length === 0 ? <Empty icon={<Film />} title="No repeated problem">Problems that happen in several sessions show up here.</Empty> : (
            <div className="grid gap-4 lg:grid-cols-2">
              {data.patterns.map((p) => (
                <Panel key={p.kind} className="gap-3">
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="text-[14px] font-semibold capitalize">{p.kind.replace(/_/g, " ")}</div>
                      <div className="text-[12.5px] text-muted-foreground">{p.events} times in {p.sessions.length} sessions</div>
                    </div>
                    <Button size="sm" variant="outline" onClick={async () => {
                      try { const r = await call<{ path?: string; error?: string }>("make_case", p.kind); if (r.error) toast.error(r.error); else { toast.success("Test case saved"); reload() } }
                      catch (e) { toast.error((e as Error).message) }
                    }}><FileCheck2 /> Make test case</Button>
                  </div>
                  <p className="text-[13px]">{p.hint}</p>
                  <div className="flex flex-wrap gap-1.5">{[...p.models, ...p.decks].map((x) => <Pill key={x}>{x}</Pill>)}</div>
                </Panel>
              ))}
            </div>
          )}
          <div className="text-[12.5px] text-muted-foreground">{data.cases.length} test case{data.cases.length === 1 ? "" : "s"} saved in <span className="font-mono">{data.folder}</span></div>
        </>
      )}
    </div>
  )
}
