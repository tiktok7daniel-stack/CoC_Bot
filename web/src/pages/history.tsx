import { toast } from "sonner"
import { Download } from "lucide-react"
import { Button } from "@/components/ui/button"
import { PageHeader, Stat, Pill, ErrorState, Loading } from "@/components/cf/kit"
import { DataTable, type Col } from "@/components/cf/data-table"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { HistoryRow, Totals } from "@/lib/types"

/** Short names for the problem counters a session records (keys from the model worker). */
const PROBLEM: Record<string, string> = {
  observation_rejected: "frames rejected", stale_frame: "stale frames", brain_returned_none: "no decision",
  no_recognized_cards: "cards not seen", proposal_rejected: "plays refused", worker_error: "worker errors",
}

const cols: Col<HistoryRow>[] = [
  { accessorKey: "started_text", header: "Started", cell: (c) => <span className="whitespace-nowrap tabular">{c.getValue() as string}</span> },
  { accessorKey: "model", header: "Model", cell: (c) => <span className="line-clamp-1 max-w-[220px]">{(c.getValue() as string) ?? "–"}</span> },
  { accessorKey: "deck", header: "Deck", cell: (c) => <span className="line-clamp-1 max-w-[200px]">{(c.getValue() as string) ?? "–"}</span> },
  { accessorKey: "result", header: "Result", cell: (c) => { const v = c.getValue() as string; return <Pill tone={v === "win" ? "good" : v === "loss" ? "bad" : "idle"}>{v === "unknown" ? "not read" : v}</Pill> } },
  { id: "crowns", header: "Crowns", accessorFn: (r) => r.crowns_for != null ? `${r.crowns_for}–${r.crowns_against}` : "", cell: (c) => <span className="tabular">{c.getValue() as string}</span> },
  { accessorKey: "duration_s", header: "Duration", cell: (c) => { const d = c.getValue() as number | null; return <span className="tabular">{d != null ? `${Math.floor(d / 60)}:${String(Math.floor(d % 60)).padStart(2, "0")}` : ""}</span> } },
  { accessorKey: "plays_proposed", header: "Plays", cell: (c) => <span className="tabular">{c.getValue() as number}</span> },
  { id: "p95", header: "Inference p95", accessorFn: (r) => r.inference_ms_p95, cell: (c) => <span className="tabular">{c.getValue() != null ? `${c.getValue()} ms` : ""}</span> },
  { id: "errors", header: "Problems", accessorFn: (r) => Object.entries(r.errors).map(([k, v]) => `${PROBLEM[k] ?? k.replace(/_/g, " ")} ${v}`).join(", "), cell: (c) => <span className="line-clamp-1 max-w-[220px] text-muted-foreground" title={c.getValue() as string}>{c.getValue() as string}</span> },
]

export default function History() {
  const { data, error, loading, reload } = useCall<{ rows: HistoryRow[]; totals: Totals }>("history")
  const exp = async (kind: string) => {
    try { const r = await call<{ path: string }>("history_export", kind); toast.success(`Saved ${r.path}`) } catch (e) { toast.error((e as Error).message) }
  }
  return (
    <div className="space-y-6">
      <PageHeader title="Match History" description="Sessions played from this app. A result is shown only when the result screen was read."
        actions={<><Button variant="outline" onClick={() => exp("csv")}><Download /> CSV</Button><Button variant="outline" onClick={() => exp("json")}><Download /> JSON</Button></>} />
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={6} /> : data && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Sessions" value={data.totals.sessions} />
            <Stat label="With a result" value={data.totals.with_result} />
            <Stat label="Wins" value={data.totals.wins} tone={data.totals.wins ? "good" : undefined} />
            <Stat label="Losses" value={data.totals.losses} tone={data.totals.losses ? "bad" : undefined} />
            <Stat label="Win rate" value={data.totals.win_rate == null ? null : data.totals.win_rate * 100} suffix="%" />
            <Stat label="Plays proposed" value={data.totals.plays} />
          </div>
          <DataTable data={data.rows} columns={cols} rowKey={(r) => r.id} empty="No session yet." />
          <p className="text-[12px] text-muted-foreground">The latest 20 sessions are kept.</p>
        </>
      )}
    </div>
  )
}
