// Per model: what it needs (engine, weights, card data) and whether this PC has it; read from royale/readiness.py.
import { ShieldCheck, RefreshCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { DataTable, type Col } from "@/components/cf/data-table"
import { ErrorState, Loading, Pill, type Tone } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import { useState } from "react"

export type ModelReady = {
  key: string; name: string; family: string; architecture: string; checkpoint: string | null; present: boolean; size_mb: number | null
  sha_pinned: string | null; integrity: string; engines: string[]; data_version: string; deck: string
  live: { allowed: boolean; why: string }; simulator: { allowed: boolean; why: string }; ready: string; why: string
}
const TONE: Record<string, Tone> = { Verified: "good", Available: "info", Compatible: "info", Unavailable: "bad", "Update required": "warn", Unsupported: "bad", "Not tested": "idle" }
export const statusTone = (s: string): Tone => TONE[s] ?? "idle"

const cols: Col<ModelReady>[] = [
  { accessorKey: "name", header: "Model", cell: (c) => <div><div className="font-medium">{c.row.original.name}</div><div className="text-[11.5px] text-muted-foreground">{c.row.original.family} · {c.row.original.architecture}</div></div> },
  { id: "engines", header: "Runs on", accessorFn: (r) => r.engines.join(", "), cell: (c) => <span className="text-[12.5px]">{(c.getValue() as string) || "–"}</span> },
  { accessorKey: "data_version", header: "Card data", cell: (c) => <span className="text-[12.5px]">{c.getValue() as string}</span> },
  { accessorKey: "deck", header: "Decks" },
  { accessorKey: "integrity", header: "Weights", cell: (c) => <Pill tone={c.getValue() === "matches" ? "good" : c.getValue() === "DIFFERENT" ? "bad" : "idle"} title={c.row.original.checkpoint ?? ""}>{c.getValue() as string}</Pill> },
  { id: "live", header: "Live game", accessorFn: (r) => r.live.allowed, cell: (c) => <Pill tone={c.row.original.live.allowed ? "good" : "idle"} title={c.row.original.live.why || undefined}>{c.row.original.live.allowed ? "allowed" : "no"}</Pill> },
  { accessorKey: "ready", header: "Ready", cell: (c) => <Pill tone={statusTone(c.getValue() as string)} title={c.row.original.why || undefined}>{c.getValue() as string}</Pill> },
]

export function ReadinessTable({ filter, title = "Models" }: { filter?: (m: ModelReady) => boolean; title?: string }) {
  const [verify, setVerify] = useState(false)
  const r = useCall<{ models: ModelReady[] }>("readiness", verify)
  if (r.error) return <ErrorState error={r.error} retry={r.reload} />
  if (!r.data) return <Loading rows={5} />
  const rows = r.data.models.filter((m) => !filter || filter(m))
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="text-[13px] text-muted-foreground">{title}: {rows.filter((m) => m.ready === "Verified" || m.ready === "Available").length} of {rows.length} ready here</div>
        <Button variant="outline" size="sm" onClick={() => verify ? r.reload() : setVerify(true)} disabled={r.loading}>
          {r.loading ? <RefreshCw className="animate-spin" /> : <ShieldCheck />} Check weights (SHA-256)
        </Button>
      </div>
      <DataTable columns={cols} data={rows} />
    </div>
  )
}
