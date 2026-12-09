import { useApp } from "@/lib/app-state"
import { Panel } from "@/components/cf/kit"

export function SessionStatus() {
  const { state, app } = useApp()
  if (!app || !state?.session) return null
  const s = state.session
  return <Panel className="gap-2" aria-label="Session diagnostics">
    <div className="text-sm font-semibold">Session · {s.active ? s.record_only ? "Just record / observation" : "Control" : "Stopped"}</div>
    <div className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
      <div>Capture: {s.frame ? `${s.frame.source} · frame ${s.frame.id} · ${s.frame.age_ms} ms` : "No valid frame"}</div>
      <div>Play area: {s.frame?.bounds.join(", ") || "Not measured"}</div>
      <div>Memory: {s.memory.status}{s.memory.version ? ` · build ${s.memory.version}` : ""} · {s.memory.reason}</div>
      <div>LarryZero: {state.memory_backend?.larryzero.reason || "Not checked"}</div>
    </div>
    {s.reason && <p className="text-xs">{s.reason}</p>}
    {s.recording?.reason && <p className="text-xs">{s.recording.reason}</p>}
    {s.decision && <p className="break-all font-mono text-xs">{s.decision.command} · {s.decision.model} · frame {s.decision.frame} · {s.decision.action_id}</p>}
  </Panel>
}
