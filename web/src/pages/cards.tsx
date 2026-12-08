import { Fragment, type ReactNode, useMemo, useState } from "react"
import { Search } from "lucide-react"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { CardArt, ChampionBadge, ErrorState, Loading, PageHeader, Pill, Empty, Panel, FormBadge, Seg } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import type { CardRow, CardsAnswer, Form } from "@/lib/types"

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
              <CardArt file={c.file} name={c.name} cost={c.cost} art={c.forms[0]?.art} size={84}
                className="transition-transform duration-150 group-hover:-translate-y-0.5 motion-reduce:transition-none motion-reduce:group-hover:translate-y-0" />
              <span className="mt-1.5 w-full truncate text-center text-[12.5px] font-medium">{c.name}</span>
              <span className="mt-1 flex h-5 gap-1">{c.rarity === "Champion" ? <ChampionBadge /> : c.forms.filter((f) => f.variant !== "base").map((f) => <FormBadge key={f.variant} variant={f.variant} verified={f.verified} />)}</span>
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

const FORM_NAME = { base: "Normal", evo: "Evolution", hero: "Hero" } as const
const ART_TEXT: Record<string, [string, "good" | "warn" | "bad" | "idle"]> = {
  original: ["Original", "good"], unavailable: ["Not available", "warn"], capture: ["Screen capture", "warn"], missing: ["None", "idle"],
}

/** Each question about a form answered on its own: is it in the game, is there art, does vision read it, does the
 *  simulator have it, which models were trained with it. */
function FormSupport({ forms, champion }: { forms: Form[]; champion: boolean }) {
  const cell = (text: string, tone: "good" | "warn" | "bad" | "idle", title?: string) => (
    <td className="px-2 py-1.5 text-center"><Pill tone={tone} title={title} className="h-5 px-1.5 text-[11px]">{text}</Pill></td>
  )
  const rows: [string, (f: Form) => ReactNode][] = [
    ["In the game", (f) => f.release ? cell(f.release === "confirmed" ? "Confirmed" : "Unverified", f.release === "confirmed" ? "good" : "warn", [f.why, ...(f.evidence ?? [])].filter(Boolean).join("\n")) : cell("–", "idle")],
    ["Art", (f) => { const [t, tone] = ART_TEXT[f.art ?? "missing"] ?? ["–", "idle"]; return cell(t, tone, f.art_source ?? undefined) }],
    ["Vision", (f) => f.vision == null ? cell("–", "idle") : cell(f.vision ? "Reads it" : "Not yet", f.vision ? "good" : "idle")],
    ["Simulator", (f) => f.simulation == null ? cell("–", "idle") : cell(f.simulation ? "In tables" : "No", f.simulation ? "good" : "idle", f.simulation ? "The CRForge game tables have this form. How the simulator plays it is not checked here." : "The CRForge game tables do not have this form.")],
    ["Models", (f) => f.models == null ? cell("–", "idle") : cell(f.models.length ? `${f.models.length} trained` : "None", f.models.length ? "good" : "idle", f.models.join("\n") || "No model was trained with this form")],
  ]
  return (
    <div className="space-y-1.5">
      <table className="w-full text-[12.5px]">
        <thead><tr><th className="sr-only">Question</th>{forms.map((f) => <th key={f.variant} className="px-2 pb-1 text-center text-[11.5px] font-medium text-muted-foreground">{FORM_NAME[f.variant]}</th>)}</tr></thead>
        <tbody>{rows.map(([k, fn]) => <tr key={k} className="border-t border-border/60"><th scope="row" className="py-1.5 pr-2 text-left font-normal text-muted-foreground">{k}</th>{forms.map((f) => <Fragment key={f.variant}>{fn(f)}</Fragment>)}</tr>)}</tbody>
      </table>
      {forms.some((f) => f.release === "unverified") && <p className="text-[11.5px] text-muted-foreground">Unverified forms are shown but never used for automatic play.</p>}
      {champion && <p className="text-[11.5px] text-muted-foreground">A Champion's ability is part of the card; it is not a Hero form.</p>}
    </div>
  )
}

function CardDetail({ c, conflicts }: { c: CardRow; conflicts: { field: string; kept: unknown; why: string }[] }) {
  const rows: [string, string | number | null | undefined][] = [
    ["Card ID", c.id_inferred ? `${c.id} (inferred)` : c.id], ["Elixir", c.cost], ["Type", KIND_NAME[c.kind] ?? c.kind], ["Rarity", c.rarity && c.rarity[0].toUpperCase() + c.rarity.slice(1)], ["Hitpoints (lvl 1)", c.hitpoints],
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
              <CardArt file={f.picture} name={c.name} cost={c.cost} variant={f.variant} exact={f.exact} verified={f.verified} art={f.art} size={86} />
              <span className="mt-1 text-[12px] font-medium">{FORM_NAME[f.variant]}</span>
            </div>
          ))}
        </div>
        <FormSupport forms={c.forms} champion={c.rarity === "Champion"} />
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-[13px]">
          {rows.filter(([, v]) => v != null && v !== "").map(([k, v]) => (
            <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="text-right tabular font-medium">{v}</dd></div>
          ))}
        </dl>
        {c.cost_by_version && <Panel className="p-3 text-[12.5px]">Elixir by game version: {Object.entries(c.cost_by_version).map(([v, n]) => `${v}: ${n}`).join(" · ")}</Panel>}
        {conflicts.length > 0 && (
          <div className="space-y-2">
            <div className="text-[12px] font-medium text-muted-foreground">Sources disagree</div>
            {conflicts.map((x, i) => <Panel key={i} className="p-3 text-[12.5px]"><p><b className="capitalize">{x.field}</b>: kept {String(x.kept)}. {x.why}</p></Panel>)}
          </div>
        )}
        <div className="flex flex-wrap gap-1.5"><Pill>{c.version}</Pill><Pill title={c.source}>Source</Pill></div>
        <Button variant="outline" className="w-full" onClick={() => navigator.clipboard?.writeText(String(c.id))}>Copy card ID</Button>
      </div>
    </>
  )
}
