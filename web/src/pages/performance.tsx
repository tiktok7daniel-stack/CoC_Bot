import { useEffect, useRef, useState } from "react"
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { PageHeader, Stat, Panel, Section, ErrorState, Pill } from "@/components/cf/kit"
import { call } from "@/lib/bridge"
import { useApp } from "@/lib/app-state"
import type { Perf } from "@/lib/types"

type Sample = { t: number; cpu: number; ram: number; gpu: number | null }
const EVERY = 2000

/** Real readings only (psutil, nvidia-smi, the model's own timings), every 2 s while this page is open. */
export default function Performance() {
  const { app } = useApp()
  const [now, setNow] = useState<Perf | null>(null)
  const [err, setErr] = useState<Error | null>(null)
  const [samples, setSamples] = useState<Sample[]>([])
  const start = useRef(Date.now())
  useEffect(() => {
    let alive = true
    const tick = () => call<Perf>("perf").then((p) => {
      if (!alive) return
      setNow(p); setErr(null)
      setSamples((s) => [...s.slice(-89), { t: Math.round((Date.now() - start.current) / 1000), cpu: p.cpu_pct, ram: p.app_rss_mb, gpu: p.gpu?.util_pct ?? null }])
    }).catch((e) => alive && setErr(e))
    tick()
    const id = setInterval(tick, EVERY)
    return () => { alive = false; clearInterval(id) }
  }, [])
  return (
    <div className="space-y-6">
      <PageHeader title="Performance" description="This PC and this app, measured every 2 seconds while the page is open. Inference times are the model's own answers this session." />
      {err && <ErrorState error={err} />}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="CPU (whole PC)" value={now?.cpu_pct ?? null} decimals={0} suffix="%" hint={now ? `${now.cores} logical cores` : undefined} />
        <Stat label="This app's memory" value={now?.app_rss_mb ?? null} decimals={0} suffix="MB" hint={now ? (app ? `${now.app_processes} process${now.app_processes === 1 ? "" : "es"} (window + web engine)` : "preview server, not the app") : undefined} />
        <Stat label="RAM in use (PC)" value={now?.ram_used_pct ?? null} decimals={0} suffix="%" hint={now ? `of ${now.ram_total_gb} GB` : undefined} />
        <Stat label="GPU" value={now?.gpu?.util_pct ?? null} decimals={0} suffix="%" hint={now?.gpu ? `${now.gpu.name} · ${Math.round(now.gpu.mem_used_mb)} / ${Math.round(now.gpu.mem_total_mb)} MB` : "no NVIDIA GPU reading"} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Chart title="CPU and GPU, %" data={samples} keys={[{ k: "cpu", c: "var(--chart-1)", n: "CPU" }, { k: "gpu", c: "var(--chart-2)", n: "GPU" }]} max={100} />
        <Chart title="This app's memory, MB" data={samples} keys={[{ k: "ram", c: "var(--chart-3)", n: "Memory" }]} />
      </div>
      <Section title="Model inference" description="Per answer of the model this session (p50 / p95 / p99). Empty until the model runs.">
        <Panel className="flex-row flex-wrap items-center gap-3">
          {now?.inference ? <>
            <Pill tone="good">p50 {now.inference.p50} ms</Pill><Pill tone="warn">p95 {now.inference.p95} ms</Pill><Pill tone="bad">p99 {now.inference.p99} ms</Pill>
            <span className="text-[12.5px] text-muted-foreground">{now.inference.n} answers</span>
          </> : <span className="text-[13px] text-muted-foreground">No answers yet this session.</span>}
        </Panel>
      </Section>
    </div>
  )
}

function Chart({ title, data, keys, max }: { title: string; data: Sample[]; keys: { k: keyof Sample; c: string; n: string }[]; max?: number }) {
  return (
    <Panel className="gap-3">
      <div className="text-[13.5px] font-semibold">{title}</div>
      <div className="h-48" role="img" aria-label={`${title}, last ${data.length} readings`}>
        {data.length < 2 ? <div className="flex h-full items-center justify-center text-[12.5px] text-muted-foreground">Collecting readings…</div> : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: -18 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="t" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} tickFormatter={(v) => `${v}s`} stroke="var(--border)" />
              <YAxis domain={max ? [0, max] : ["auto", "auto"]} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} stroke="var(--border)" width={44} />
              <Tooltip contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }} labelFormatter={(v) => `${v} s`} />
              {keys.map((k) => <Area key={k.k} type="monotone" dataKey={k.k} name={k.n} stroke={k.c} fill={k.c} fillOpacity={0.12} strokeWidth={1.8} isAnimationActive={false} connectNulls />)}
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </Panel>
  )
}
