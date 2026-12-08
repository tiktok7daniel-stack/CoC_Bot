// Every component's version on this PC with one status (royale/readiness.py): nothing guessed, unread says so.
import { useState } from "react"
import { toast } from "sonner"
import { Smartphone } from "lucide-react"
import { Button } from "@/components/ui/button"
import { DataTable, type Col } from "@/components/cf/data-table"
import { ErrorState, Loading, Pill } from "@/components/cf/kit"
import { statusTone } from "@/components/cf/readiness"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"

type Comp = { name: string; group: string; version: string; status: string; note: string }
const cols: Col<Comp>[] = [
  { accessorKey: "group", header: "Part", cell: (c) => <span className="text-muted-foreground">{c.getValue() as string}</span> },
  { accessorKey: "name", header: "Component", cell: (c) => <span className="font-medium">{c.getValue() as string}</span> },
  { accessorKey: "version", header: "Version", cell: (c) => <span className="tabular">{c.getValue() as string}</span> },
  { accessorKey: "status", header: "Status", cell: (c) => <Pill tone={statusTone(c.getValue() as string)}>{c.getValue() as string}</Pill> },
  { accessorKey: "note", header: "Note", cell: (c) => <span className="text-[12px] text-muted-foreground">{c.getValue() as string}</span> },
]

export function Versions() {
  const r = useCall<{ components: Comp[] }>("components")
  const [busy, setBusy] = useState(false)
  const check = async () => {
    setBusy(true)
    try {
      const g = await call<{ version?: string; error?: string; device?: string }>("game_version_check")
      if (g?.error) toast.error(g.error); else toast.success(`Clash Royale ${g?.version} on ${g?.device}`)
      r.reload()
    } catch (e) { toast.error((e as Error).message) } finally { setBusy(false) }
  }
  if (r.error) return <ErrorState error={r.error} retry={r.reload} />
  if (!r.data) return <Loading rows={6} />
  return (
    <div className="space-y-2">
      <div className="flex justify-end"><Button variant="outline" size="sm" onClick={check} disabled={busy}><Smartphone /> {busy ? "Reading…" : "Check game version (ADB, read-only)"}</Button></div>
      <DataTable columns={cols} data={r.data.components} rowKey={(c) => c.group + c.name} />
    </div>
  )
}
