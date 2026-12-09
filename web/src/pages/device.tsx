import { useState } from "react"
import { EmulatorChoices, type EmulatorCopy } from "@/components/cf/emulator-choices"
import { MonitorSmartphone, RefreshCw, ShieldCheck, Usb } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Pill, ErrorState, Loading, Section, Empty, Dot } from "@/components/cf/kit"
import { DataTable, type Col } from "@/components/cf/data-table"
import { useApp } from "@/lib/app-state"
import { useCall } from "@/lib/use-call"

type Dev = { serial: string; state: string; model: string; game?: string; resolution?: string }
type Scan = { emulators: string[]; devices: Dev[]; adb: string | null; adb_error?: string; emulators_error?: string }
const cols: Col<Dev>[] = [
  { accessorKey: "serial", header: "ADB serial", cell: (c) => <span className="font-mono text-[12px]">{c.getValue() as string}</span> },
  { accessorKey: "state", header: "State", cell: (c) => <Pill tone={c.getValue() === "device" ? "good" : "warn"}>{c.getValue() as string}</Pill> },
  { accessorKey: "model", header: "Model" },
  { accessorKey: "game", header: "Clash Royale", cell: (c) => <Pill tone={c.getValue() === "installed" ? "good" : "idle"}>{(c.getValue() as string) ?? "–"}</Pill> },
  { accessorKey: "resolution", header: "Screen", cell: (c) => <span className="tabular">{(c.getValue() as string) ?? ""}</span> },
]

function DeviceChoices() {
  const { data, error, loading, reload } = useCall<{ devices: EmulatorCopy[] }>("setup_check")
  return <Panel className="gap-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-semibold">Emulators for play</h2>
      <Button size="sm" variant="outline" disabled={loading} onClick={reload}><RefreshCw />Refresh devices</Button>
    </div>
    {loading && !data ? <Loading rows={2} /> : error ? <ErrorState error={error} retry={reload} />
      : <EmulatorChoices copies={data?.devices ?? []} busy={loading} onSelected={reload} />}
  </Panel>
}

export default function Device() {
  const { data, error, loading, reload } = useCall<Scan>("device_scan")
  const { app, state } = useApp()
  const [choosing, setChoosing] = useState(false)
  return (
    <div className="space-y-6">
      <PageHeader title="Device" description="The emulator the app plays on, found by itself. Read-only checks: nothing on the emulator is changed here."
        actions={<>
          <Button variant="outline" onClick={reload}><RefreshCw /> Detect again</Button>
          <Button disabled={!app} aria-expanded={choosing} onClick={() => setChoosing(!choosing)}><Usb /> Choose emulator</Button>
        </>} />
      {choosing && <DeviceChoices />}
      <Panel className="flex-row flex-wrap items-center gap-4">
        <div className="flex items-center gap-2"><Dot tone={state?.device?.adb_ready ? "good" : "warn"} /><span className="text-[13px]">Play uses: <b>{state?.device ? (state.device.title || state.device.name || state.device.emulator) : app ? "not chosen" : "–"}</b></span></div>
        {data && <>
          <span className="text-[13px] text-muted-foreground">Emulators running: {data.emulators.join(", ") || "none"}</span>
          <span className="truncate text-[13px] text-muted-foreground" title={data.adb ?? ""}>ADB: {data.adb ?? "not found"}</span>
        </>}
      </Panel>
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={3} /> : data && (
        <Section title="Connected devices">
          {data.devices.length ? <DataTable data={data.devices} columns={cols} rowKey={(r) => r.serial} /> : (
            <Empty icon={<MonitorSmartphone />} title="No device connected">{data.adb_error ?? "Start LDPlayer or MuMu with Clash Royale, then Detect again."}</Empty>
          )}
        </Section>
      )}
      <Panel className="flex-row items-start gap-3">
        <ShieldCheck className="mt-0.5 size-5 shrink-0 text-primary" />
        <div className="text-[13px]"><div className="font-medium">Screen only</div><div className="text-muted-foreground">Crownlab reads the emulator's screen and taps through ADB. It never reads game memory, injects code or changes the game.</div></div>
      </Panel>
    </div>
  )
}
