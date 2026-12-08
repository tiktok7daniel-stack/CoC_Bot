import { useMemo, useState } from "react"
import { PageHeader, EvidenceLabel, ErrorState, Loading } from "@/components/cf/kit"
import { DataTable, type Col } from "@/components/cf/data-table"
import { useCall } from "@/lib/use-call"
import type { EvidenceItem } from "@/lib/types"
import { cn } from "@/lib/utils"

const LABELS = ["VERIFIED", "RECORDED", "EXPERIMENTAL", "NOT RUN", "REJECTED"]
const cols: Col<EvidenceItem>[] = [
  { accessorKey: "label", header: "Status", cell: (c) => <EvidenceLabel label={c.getValue() as string} /> },
  { accessorKey: "area", header: "Area" },
  { accessorKey: "what", header: "What", cell: (c) => <span className="block min-w-[220px] max-w-[340px] whitespace-normal font-medium">{c.getValue() as string}</span> },
  { accessorKey: "result", header: "Result", cell: (c) => <span className="block min-w-[300px] max-w-[520px] whitespace-normal text-muted-foreground">{c.getValue() as string}</span> },
  { accessorKey: "source", header: "Evidence", cell: (c) => <span className="block max-w-[200px] truncate font-mono text-[11.5px] text-muted-foreground" title={c.getValue() as string}>{c.getValue() as string}</span> },
]

export default function Knowledge() {
  const { data, error, loading, reload } = useCall<{ items: EvidenceItem[]; counts: Record<string, number> }>("knowledge")
  const [only, setOnly] = useState<string | null>(null)
  const rows = useMemo(() => (data?.items ?? []).filter((i) => !only || i.label === only), [data, only])
  return (
    <div className="space-y-5">
      <PageHeader title="Knowledge" description="Every result with how far it reaches: verified (measured here), recorded (real sessions), experimental (built, not acting), not run, or rejected." />
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={6} /> : data && (
        <>
          <div className="flex flex-wrap gap-2">
            {LABELS.map((l) => (
              <button key={l} type="button" onClick={() => setOnly(only === l ? null : l)} aria-pressed={only === l}
                className={cn("inline-flex items-center gap-2 rounded-full pr-2.5 transition-opacity", only && only !== l && "opacity-45")}>
                <EvidenceLabel label={l} /><span className="tabular text-[12.5px] text-muted-foreground">{data.counts[l] ?? 0}</span>
              </button>
            ))}
          </div>
          <DataTable data={rows} columns={cols} />
        </>
      )}
    </div>
  )
}
