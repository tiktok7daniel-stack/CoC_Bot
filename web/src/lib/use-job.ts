// One background job (royale/jobs.py) per section: started, followed (poll), commanded and stopped from the page.
// The job's id lives in this module, so leaving the page and coming back finds the same job running.
import { useCallback, useEffect, useRef, useState } from "react"
import { call } from "./bridge"
// what a simulator job sends: its newest frame and each decision (battles are watched in CRForge's own window)
export type SimFrame = {
  engine: string; tick: number; seconds: number; elixir: [number, number]
  hands: { card: string; cost: number; ready: boolean }[][]
  towers: [number[], number[]]
  units: { side: 0 | 1; card: string; x: number; y: number; life: number; flying: boolean; building: boolean; deploying: boolean }[]
  balance: number; done: boolean; winner: number | null
}
export type SimDecision = { tick: number; seat: number; card: string; x: number; y: number; confidence: number | null }

export type JobEvent = { seq: number; event: string; [k: string]: unknown }
export type UState = {
  schema: string; source: string; engine: string | null; truth: boolean; t: number; phase: string
  elixir: { own: { value: number | null; kind: string; confidence: number }; enemy: { value: number | null; kind: string; confidence: number } }
  hand: { own: string[]; enemy: string[] | null; enemy_known: string }
  towers: Record<string, number>; units: { id: string; card: string; side: string; x: number; y: number; life: number | null; known: string }[]
}
export type Fidelity = { frames: number; enemy_elixir_abs: number | null; own_elixir_abs: number | null; tower_abs: number | null; unit_recall: number | null; unit_precision: number | null; position_err_tiles: number | null }
export type JobView = {
  id: string; kind: string; title: string; status: "starting" | "running" | "stopping" | "finished" | "failed" | "stopped"
  error: string | null; code: number | null; started: number; ended: number | null; argv: string[]; log: string; seq: number
  battle: JobEvent | null; score: { wins: number; losses: number; draws: number } | null; result: JobEvent | null
  results: { winner: number | null; seconds: number; towers: number[][]; replay: string | null }[]
  events: JobEvent[]; frame: SimFrame | null; state: { truth: UState; seat: UState; fidelity: Fidelity; observe_ms: number } | null
  decisions: SimDecision[]
}

const current: Record<string, string | undefined> = {}
const logs: Record<string, JobEvent[]> = {}

export function useJob(section: string) {
  const [job, setJob] = useState<JobView | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const since = useRef(0)
  const live = job && (job.status === "running" || job.status === "starting" || job.status === "stopping")

  const poll = useCallback(async () => {
    const id = current[section]
    if (!id) return
    try {
      const v = await call<JobView>("job_poll", id, since.current)
      if (v.events.length) {
        logs[section] = [...(logs[section] ?? []), ...v.events].slice(-300)
        since.current = v.seq
      }
      setJob(v)
    } catch (e) { setError(e as Error) }
  }, [section])

  useEffect(() => { since.current = 0; logs[section] = []; poll() }, [poll, section])
  useEffect(() => {
    if (!live) return
    const t = window.setInterval(poll, 250)
    return () => window.clearInterval(t)
  }, [live, poll])

  const start = useCallback(async (kind: string, options: Record<string, unknown>, title = "") => {
    setError(null)
    try {
      const v = await call<JobView>("job_start", kind, options, title)
      current[section] = v.id
      since.current = 0
      logs[section] = []
      setJob(v)
      return v
    } catch (e) { setError(e as Error); return null }
  }, [section])
  const stop = useCallback(async () => { if (current[section]) { await call("job_stop", current[section]).catch(() => {}); poll() } }, [poll, section])
  const command = useCallback(async (cmd: string, value?: number) => {
    if (current[section]) await call("job_command", current[section], cmd, value ?? null).catch(() => {})
  }, [section])
  return { job, error, live: Boolean(live), start, stop, command, log: logs[section] ?? [] }
}
