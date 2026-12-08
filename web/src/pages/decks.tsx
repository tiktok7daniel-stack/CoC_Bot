import { useMemo, useState } from "react"
import { toast } from "sonner"
import { Copy, Heart, Link2, Plus, Search, Trash2, GraduationCap, Play as PlayIcon, Layers } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { Panel, PageHeader, DeckStrip, Seg, Pill, SupportPill, ErrorState, Loading, Empty } from "@/components/cf/kit"
import { DeckBuilder } from "@/components/cf/deck-builder"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { Deck, DecksAnswer } from "@/lib/types"
import type { PageKey } from "@/lib/nav"

const TABS = [
  { key: "all", name: "Active" },
  { key: "Trained", name: "Trained" },
  { key: "Simulation", name: "Simulation" },
  { key: "custom", name: "My decks" },
  { key: "favorites", name: "Favourites" },
  { key: "archived", name: "Archived" },
] as const
const LABEL_TONE: Record<string, "good" | "info" | "idle" | "warn"> = { Trained: "good", Compatible: "info", Simulation: "info", Custom: "idle", Untested: "warn" }
const PAGE = 24
const SOURCE: Record<string, string> = { model: "Model deck", meta: "Archived meta", archive: "Archived pro replays", featured: "Archived featured", custom: "My deck", simulation: "CRForge / FirstLight" }

export default function Decks({ go }: { go: (p: PageKey) => void }) {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("all")
  const [q, setQ] = useState("")
  const [query, setQuery] = useState("")
  const [shown, setShown] = useState(PAGE)
  const [building, setBuilding] = useState(false)
  const [importing, setImporting] = useState(false)
  const { data, error, loading, reload } = useCall<DecksAnswer>("decks", query, tab === "all" ? null : tab)
  const counts = data?.matrix

  return (
    <div className="space-y-5">
      <PageHeader title="Decks" description="Decks the models were trained on, decks the simulators play, and your own. Old prebuilt decks are archived (kept, not shown here). A deck being here does not mean a model plays it; no win rate is shown that was not measured."
        actions={<>
          <Button variant="outline" onClick={() => setImporting(true)}><Link2 /> Import link</Button>
          <Button onClick={() => setBuilding(true)}><Plus /> Build deck</Button>
        </>} />
      {counts && (
        <div className="flex flex-wrap gap-2 text-[12.5px]">
          <SupportPill level="Fully Supported" /><span className="mr-3 self-center tabular text-muted-foreground">{counts["Fully Supported"] ?? 0}</span>
          <SupportPill level="Experimentally Supported" /><span className="mr-3 self-center tabular text-muted-foreground">{counts["Experimentally Supported"] ?? 0}</span>
          <SupportPill level="Requires Training" /><span className="mr-3 self-center tabular text-muted-foreground">{counts["Requires Training"] ?? 0}</span>
          <SupportPill level="Unsupported" /><span className="self-center tabular text-muted-foreground">{counts["Unsupported"] ?? 0}</span>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Seg label="Deck filter" value={tab} set={(v) => { setTab(v as typeof tab); setShown(PAGE) }} items={TABS.map((t) => ({ k: t.key, n: t.name }))} />
        <form className="relative ml-auto w-full max-w-xs" onSubmit={(e) => { e.preventDefault(); setQuery(q); setShown(PAGE) }} role="search">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => setQuery(q)} placeholder="Card, archetype or name" className="h-9 pl-8" aria-label="Search decks" />
        </form>
      </div>
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={6} /> : data && (
        data.decks.length === 0 ? (
          <Empty icon={<Layers />} title={tab === "favorites" ? "No favourites yet" : tab === "custom" ? "No decks of your own yet" : "No deck matches"}
            action={tab === "custom" ? <Button onClick={() => setBuilding(true)}><Plus /> Build deck</Button> : undefined}>
            {tab === "favorites" ? "Mark a deck with the heart to keep it here." : tab === "Trained" ? "Train a model for a deck in FirstLight to make it playable." : "Try another search."}
          </Empty>
        ) : (
          <>
            <div className="text-[12.5px] text-muted-foreground">{data.total} deck{data.total === 1 ? "" : "s"}{data.notes.length ? ` · ${data.notes.join("; ")}` : ""}</div>
            <div className="grid gap-4 xl:grid-cols-2">
              {data.decks.slice(0, shown).map((d) => <DeckCard key={d.id} d={d} reload={reload} go={go} />)}
            </div>
            {shown < data.decks.length && <div className="flex justify-center"><Button variant="outline" onClick={() => setShown(shown + PAGE)}>Show {Math.min(PAGE, data.decks.length - shown)} more</Button></div>}
          </>
        )
      )}
      <DeckBuilder open={building} onOpenChange={setBuilding} onSaved={() => { setTab("custom"); reload() }} />
      <ImportDialog open={importing} onOpenChange={setImporting} onSaved={() => { setTab("custom"); reload() }} />
    </div>
  )
}

function DeckCard({ d, reload, go }: { d: Deck; reload: () => void; go: (p: PageKey) => void }) {
  const { app } = useApp()
  const playable = d.support.level === "Fully Supported" || d.support.level === "Experimentally Supported"
  const run = async (name: string, ...args: unknown[]) => {
    try { return await call<{ error?: string; note?: string; deck?: string }>(name, ...args) } catch (e) { toast.error((e as Error).message) }
  }
  const sources = [d.source, ...(d.also_in ?? [])].map((s) => SOURCE[s] ?? s)
  return (
    <Panel className="gap-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="truncate text-[15px] font-semibold" title={d.name}>{d.name}</div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground">
            <SupportPill level={d.support.level} why={[d.support.why, d.support.evidence !== "not tested" && d.support.evidence].filter(Boolean).join(" · ")} />
            <span className="tabular">{d.average_elixir ?? "?"} avg</span><span aria-hidden>·</span>
            <span>{d.archetype}</span>
          </div>
        </div>
        <IconAction label={d.favorite ? "Remove from favourites" : "Add to favourites"} onClick={async () => { await run("deck_favorite", d.id, !d.favorite); reload() }}>
          <Heart className={d.favorite ? "fill-[var(--gold)] text-[var(--gold)]" : ""} />
        </IconAction>
      </div>
      <DeckStrip pictures={d.pictures} size={72} />
      <div className="flex flex-wrap items-center gap-2 border-t pt-3">
        <div className="mr-auto flex flex-wrap gap-1.5">
          {d.label && <Pill tone={LABEL_TONE[d.label] ?? "idle"}>{d.label}</Pill>}
          {sources.map((s) => <Pill key={s}>{s}</Pill>)}
          {d.check.notes.length > 0 && <Pill tone="warn" title={d.check.notes.join("\n")}>Form not verified</Pill>}
        </div>
        <IconAction label="Copy deck link" onClick={async () => { await (app ? run("copy", d.copy_url) : navigator.clipboard?.writeText(d.copy_url)); toast.success("Deck link copied") }}><Copy /></IconAction>
        {d.source === "custom" && <IconAction label="Delete this deck" onClick={async () => { await run("deck_delete", d.id); reload() }}><Trash2 /></IconAction>}
        {playable ? (
          <Button size="sm" disabled={!app} onClick={async () => {
            const r = await run("use_deck", d.id)
            if (r?.note) toast.message(r.note); else toast.success(`${d.name} chosen in Play`)
            go("play")
          }}><PlayIcon className="fill-current" /> Use</Button>
        ) : (
          <Button size="sm" variant="outline" onClick={() => { toast.message("No live model plays this deck: train or test it in FirstLight / CRForge."); go("firstlight") }}><GraduationCap /> Train in FirstLight</Button>
        )}
      </div>
    </Panel>
  )
}

function IconAction({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <Tooltip><TooltipTrigger asChild>
      <Button variant="ghost" size="icon" className="size-8 text-muted-foreground hover:text-foreground" onClick={onClick} aria-label={label}>{children}</Button>
    </TooltipTrigger><TooltipContent>{label}</TooltipContent></Tooltip>
  )
}

function ImportDialog({ open, onOpenChange, onSaved }: { open: boolean; onOpenChange: (v: boolean) => void; onSaved: () => void }) {
  const [link, setLink] = useState("")
  const [name, setName] = useState("")
  const [err, setErr] = useState("")
  const valid = useMemo(() => link.trim().length > 10, [link])
  const save = async () => {
    setErr("")
    try {
      const r = await call<{ error?: string }>("deck_import", link, name)
      if (r.error) { setErr(r.error); return }
      toast.success("Deck saved in My decks")
      onOpenChange(false); setLink(""); setName(""); onSaved()
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Import a deck</DialogTitle>
          <DialogDescription>Paste a Clash Royale deck link (Copy Deck in the game) or 8 card ids.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://link.clashroyale.com/…" aria-label="Deck link" aria-invalid={Boolean(err)} />
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name (optional)" aria-label="Deck name" />
          {err && <p className="text-[12.5px] text-destructive" role="alert">{err}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!valid} onClick={save}>Save deck</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
