// Match history: every match Crownlab played on this PC (from the session logs, royale.match_history), its sessions
// and what happened in them. A result is shown only when the result screen was read.
import { useMemo, useState } from "react"
import { AnimatePresence, motion } from "motion/react"
import { toast } from "sonner"
import { Activity, Crown, Download, Swords, SlidersHorizontal, TriangleAlert } from "lucide-react"
import { Button } from "@/components/ui/button"
import { ErrorState, Loading, Seg } from "@/components/cf/kit"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { HistoryRow, Totals } from "@/lib/types"
import type { PageProps } from "@/lib/nav"

type Match = { key: string; result: string; seconds: number | null; at: number | null; when: string; row: HistoryRow; n: number }
const PROBLEM: Record<string, string> = {
  observation_rejected: "frames rejected", stale_frame: "stale frames", brain_returned_none: "no decision",
  no_recognized_cards: "cards not seen", proposal_rejected: "plays refused", worker_error: "worker errors",
}
const DAY = 86400

export default function Matches({ go }: PageProps) {
  const { data, error, loading, reload } = useCall<{ rows: HistoryRow[]; totals: Totals }>("history")
  const [view, setView] = useState("matches")
  const [result, setResult] = useState("all")
  const [days, setDays] = useState("30")
  const [problems, setProblems] = useState(false)
  const now = Date.now() / 1000
  const rows = useMemo(() => (data?.rows ?? []).filter((r) =>
    (days === "all" || !r.started || now - r.started <= Number(days) * DAY) && (!problems || Object.keys(r.errors).length > 0)),
  [data, days, problems, now])
  const matches = useMemo<Match[]>(() => rows.flatMap((r) => (r.battles?.length ? r.battles : r.result !== "unknown" ? [{ result: r.result, seconds: r.duration_s }] : [])
    .map((b, n) => ({ key: r.id + n, result: b.result, seconds: b.seconds ?? null, at: r.started ?? null, when: r.started_text, row: r, n })))
    .filter((m) => result === "all" || m.result === (result === "wins" ? "win" : "loss")), [rows, result])
  const wins = matches.filter((m) => m.result === "win").length
  const losses = matches.filter((m) => m.result === "loss").length
  const exp = async (kind: string) => {
    try { const r = await call<{ path: string }>("history_export", kind); toast.success(`Saved ${r.path}`) } catch (e) { toast.error((e as Error).message) }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-[-0.02em]">Match history</h1>
          <p className="mt-1 text-[14px] text-muted-foreground">Every match Crownlab played on this PC.</p>
        </div>
        <Seg label="History view" value={view} set={setView} items={[
          { k: "matches", n: "Matches" }, { k: "sessions", n: `Sessions ${data ? data.rows.length : ""}`.trim() }, { k: "activity", n: "Activity" }]} />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        {view === "matches" && <Seg label="Result" value={result} set={setResult} items={[{ k: "all", n: "All" }, { k: "wins", n: "Wins" }, { k: "losses", n: "Losses" }]} />}
        <Seg label="Period" value={days} set={setDays} items={[{ k: "7", n: "7 days" }, { k: "30", n: "30 days" }, { k: "all", n: "All time" }]} />
        <button type="button" role="switch" aria-checked={problems} onClick={() => setProblems(!problems)} className="crown-switch">
          <span aria-hidden /> Sessions with problems
        </button>
        <div className="ml-auto flex gap-2">
          <Button variant="ghost" size="sm" onClick={() => exp("csv")}><Download />CSV</Button>
          <Button variant="ghost" size="sm" onClick={() => exp("json")}><Download />JSON</Button>
        </div>
      </div>

      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={6} /> : <AnimatePresence mode="wait" initial={false}>
        <motion.div key={view} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }}>
          {view === "matches" && (matches.length ? <>
            <div className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-[13px] text-muted-foreground">
              <span><b className="text-foreground tabular">{matches.length}</b> matches</span>
              <span><b className="text-success tabular">{wins}</b> wins</span>
              <span><b className="text-destructive tabular">{losses}</b> losses</span>
              {wins + losses > 0 && <span><b className="text-foreground tabular">{Math.round((wins / (wins + losses)) * 100)}%</b> won</span>}
            </div>
            <ul className="crown-list">
              {matches.map((m, i) => <motion.li key={m.key} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 12) * 0.015, duration: 0.14 }}
                className="crown-match" data-result={m.result}>
                <span className="crown-result">{m.result === "win" ? "Win" : m.result === "loss" ? "Loss" : "Draw"}</span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[14px] font-medium">{m.row.deck ?? "Deck not recorded"}</div>
                  <div className="truncate text-[12.5px] text-muted-foreground">{[m.row.model, m.row.mode !== "unknown" && m.row.mode, m.row.device].filter(Boolean).join(" · ")}</div>
                </div>
                {m.n === 0 && m.row.crowns_for != null && <span className="hidden items-center gap-1 text-[13px] tabular sm:flex"><Crown className="size-3.5 text-warning" aria-hidden />{m.row.crowns_for}–{m.row.crowns_against}</span>}
                <span className="w-14 text-right text-[13px] text-muted-foreground tabular">{clock(m.seconds)}</span>
                <span className="hidden w-36 text-right text-[12.5px] text-muted-foreground tabular md:block">{m.when}</span>
              </motion.li>)}
            </ul>
          </> : <Nothing go={go} filtered={Boolean(data?.rows.length)} />)}

          {view === "sessions" && (rows.length ? <ul className="crown-list">
            {rows.map((r) => <li key={r.id} className="crown-match" data-result={r.result}>
              <span className="crown-result">{r.result === "unknown" ? "–" : r.result === "win" ? "Win" : r.result === "loss" ? "Loss" : "Draw"}</span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[14px] font-medium">{r.model ?? "Model not recorded"}</div>
                <div className="truncate text-[12.5px] text-muted-foreground">{[r.deck, `${r.battles?.length ?? 0} matches`, `${r.plays_proposed} plays`,
                  r.inference_ms_p95 != null && `p95 ${r.inference_ms_p95} ms`].filter(Boolean).join(" · ")}</div>
              </div>
              {Object.keys(r.errors).length > 0 && <TriangleAlert className="size-4 text-warning" aria-label="Problems recorded" />}
              <span className="w-14 text-right text-[13px] text-muted-foreground tabular">{clock(r.duration_s)}</span>
              <span className="hidden w-36 text-right text-[12.5px] text-muted-foreground tabular md:block">{r.started_text}</span>
            </li>)}
          </ul> : <Nothing go={go} filtered={Boolean(data?.rows.length)} />)}

          {view === "activity" && (rows.length ? <ol className="crown-timeline">
            {rows.map((r) => <li key={r.id}>
              <span className="crown-timeline-dot" data-result={r.result} aria-hidden />
              <div className="text-[12.5px] text-muted-foreground tabular">{r.started_text}</div>
              <div className="text-[14px]"><b className="font-medium">{r.model ?? "A model"}</b> played {r.battles?.length ?? 0} {r.battles?.length === 1 ? "match" : "matches"}
                {r.deck ? <> with <b className="font-medium">{r.deck}</b></> : null}{r.duration_s != null ? ` for ${clock(r.duration_s)}` : ""}.</div>
              {Object.keys(r.errors).length > 0 && <div className="mt-0.5 text-[12.5px] text-warning">
                {Object.entries(r.errors).map(([k, v]) => `${PROBLEM[k] ?? k.replace(/_/g, " ")} ${v}`).join(", ")}</div>}
            </li>)}
          </ol> : <Nothing go={go} filtered={Boolean(data?.rows.length)} icon={<Activity className="size-6" />} />)}
        </motion.div>
      </AnimatePresence>}
    </div>
  )
}

function Nothing({ go, filtered, icon }: { go: PageProps["go"]; filtered: boolean; icon?: React.ReactNode }) {
  return (
    <div className="crown-empty">
      <span className="crown-empty-icon">{icon ?? <Swords className="size-6" />}</span>
      <h2 className="mt-4 text-[17px] font-semibold">{filtered ? "Nothing in this view" : "No matches yet"}</h2>
      <p className="mt-1.5 max-w-[46ch] text-[14px] text-muted-foreground">{filtered ? "Change the period or the filters to see more."
        : "When Crownlab plays, each match appears here with its result and length."}</p>
      {!filtered && <Button className="mt-5" onClick={() => go("setup")}><SlidersHorizontal />Set up a session</Button>}
    </div>
  )
}

const clock = (s: number | null | undefined) => s == null ? "–" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`
