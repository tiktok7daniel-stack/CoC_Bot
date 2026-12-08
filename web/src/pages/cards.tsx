import { useMemo, useState } from "react"
import { Search } from "lucide-react"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { CardArt, ErrorState, Loading, PageHeader, Pill, Empty, Panel, FormBadge, Seg } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import type { CardRow, CardsAnswer } from "@/lib/types"

const KINDS = ["all", "troop", "spell", "building", "hero"] as const
const FORMS = [{ k: "all", n: "Any form" }, { k: "evo", n: "Has evolution" }, { k: "hero", n: "Has hero" }] as const

export default function Cards() {
  const { data, error, loading, reload } = useCall<CardsAnswer>("cards")
  const [q, setQ] = useState("")
  const [kind, setKind] = useState<(typeof KINDS)[number]>("all")
  const [form, setForm] = useState<(typeof FORMS)[number]["k"]>("all")
  const [open, setOpen] = useState<CardRow | null>(null)
  const list = useMemo(() => {
    const s = q.trim().toLowerCase()
    return (data?.cards ?? []).filter((c) => (!s || c.name.toLowerCase().includes(s) || c.tags.some((t) => t.toLowerCase().includes(s)))
      && (kind === "all" || (kind === "hero" ? c.rarity === "Champion" : c.kind === kind))
      && (form === "all" || c.forms.some((f) => f.variant === form)))
  }, [data, q, kind, form])

  return (
    <div className="space-y-5">
      <PageHeader title="Cards" description={data ? `${data.meta.playable} playable cards from game data ${data.meta.version}, costs checked against ${data.meta.checked_against}. One table feeds every part of the app.` : "Every card, its forms and numbers."} />
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or trait (Ranged, Air…)" className="h-9 pl-8" aria-label="Search cards" />
        </div>
        <Seg label="Card type" value={kind} set={(v) => setKind(v as typeof kind)} items={KINDS.map((k) => ({ k, n: k === "all" ? "All" : k === "hero" ? "Champions" : `${k[0].toUpperCase()}${k.slice(1)}s` }))} />
        <Seg label="Card form" value={form} set={(v) => setForm(v as typeof form)} items={FORMS as unknown as { k: string; n: string }[]} />
        <span className="ml-auto text-[12.5px] tabular text-muted-foreground">{list.length} cards</span>
      </div>
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={6} /> : list.length === 0 ? <Empty title="No card matches">Try another name or filter.</Empty> : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(112px,1fr))] gap-x-3 gap-y-4">
          {list.map((c) => (
            <button key={c.key} type="button" onClick={() => setOpen(c)}
              className="group flex flex-col items-center rounded-xl p-2 outline-none transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring">
              <CardArt file={c.file} name={c.name} cost={c.cost} size={84} />
              <span className="mt-1.5 w-full truncate text-center text-[12.5px] font-medium">{c.name}</span>
              <span className="mt-1 flex h-5 gap-1">{c.forms.filter((f) => f.variant !== "base").map((f) => <FormBadge key={f.variant} variant={f.variant} verified={f.verified} />)}</span>
            </button>
          ))}
        </div>
      )}
      <Sheet open={Boolean(open)} onOpenChange={(v) => !v && setOpen(null)}>
        <SheetContent className="w-full overflow-y-auto sm:max-w-md">
          {open && <CardDetail c={open} conflicts={(data?.conflicts ?? []).filter((x) => x.card?.toLowerCase().replace(/[^a-z]/g, "") === open.key)} />}
        </SheetContent>
      </Sheet>
    </div>
  )
}

/** The card table calls champions "hero"; Hero is also a card form, so show "Champion". */
const KIND_NAME: Record<string, string> = { troop: "Troop", spell: "Spell", building: "Building", hero: "Champion" }

function CardDetail({ c, conflicts }: { c: CardRow; conflicts: { field: string; kept: unknown; why: string }[] }) {
  const rows: [string, string | number | null | undefined][] = [
    ["Card ID", c.id], ["Elixir", c.cost], ["Type", KIND_NAME[c.kind] ?? c.kind], ["Rarity", c.rarity && c.rarity[0].toUpperCase() + c.rarity.slice(1)], ["Hitpoints (lvl 1)", c.hitpoints],
    ["Damage (lvl 1)", c.damage], ["Hit speed", c.hit_ms ? `${(c.hit_ms / 1000).toFixed(1)} s` : null],
    ["Range", c.range_tiles != null ? `${c.range_tiles} tiles` : null], ["Speed", c.speed], ["Count", c.count],
    ["Targets", ([c.ground && "ground", c.air && "air"].filter(Boolean).join(" & ").replace(/^./, (l) => l.toUpperCase())) || null],
  ]
  return (
    <>
      <SheetHeader className="px-6 pt-6">
        <SheetTitle className="text-[18px]">{c.name}</SheetTitle>
        <SheetDescription>{c.tags.map((x) => x.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/ ([A-Z])/g, (_, l: string) => ` ${l.toLowerCase()}`)).join(" · ") || KIND_NAME[c.kind] || c.kind}</SheetDescription>
      </SheetHeader>
      <div className="space-y-6 px-6 pb-8">
        <div className="flex justify-center gap-4 rounded-xl bg-muted/50 py-5">
          {c.forms.map((f) => (
            <div key={f.variant} className="flex flex-col items-center gap-2">
              <CardArt file={f.picture} name={c.name} cost={c.cost} variant={f.variant} exact={f.exact} verified={f.verified} size={86} />
              <span className="mt-1 text-[12px] font-medium">{f.variant === "base" ? "Normal" : f.variant === "evo" ? "Evolution" : "Hero"}</span>
              {!f.verified && <span className="max-w-[110px] text-center text-[11px] text-warning">{f.why}</span>}
            </div>
          ))}
        </div>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-[13px]">
          {rows.filter(([, v]) => v != null && v !== "").map(([k, v]) => (
            <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="text-right tabular font-medium">{v}</dd></div>
          ))}
        </dl>
        {c.cost_by_version && <Panel className="p-3 text-[12.5px]">Elixir by game version: {Object.entries(c.cost_by_version).map(([v, n]) => `${v}: ${n}`).join(" · ")}</Panel>}
        {conflicts.length > 0 && (
          <div className="space-y-2">
            <div className="text-[12px] font-medium text-muted-foreground">Sources disagree</div>
            {conflicts.map((x, i) => <Panel key={i} className="p-3 text-[12.5px]"><b className="capitalize">{x.field}</b>: kept {String(x.kept)}. {x.why}</Panel>)}
          </div>
        )}
        <div className="flex flex-wrap gap-1.5"><Pill>{c.version}</Pill><Pill title={c.source}>Source</Pill></div>
        <Button variant="outline" className="w-full" onClick={() => navigator.clipboard?.writeText(String(c.id))}>Copy card ID</Button>
      </div>
    </>
  )
}
