import { useEffect, useMemo, useState } from "react"
import { toast } from "sonner"
import { Search, X, CircleCheck, CircleAlert } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { ScrollArea } from "@/components/ui/scroll-area"
import { CardArt, FormBadge, Loading, ErrorState, Pill, SupportPill } from "@/components/cf/kit"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { BuilderCard, DeckRules, Form, Support, Variant } from "@/lib/types"
import { cn } from "@/lib/utils"

type Pick = { card: BuilderCard; form: Form }
type Check = { problems: string[]; notes: string[]; evo: number; hero: number; average_elixir: number | null; cycle: number | null; support?: Support; archetype?: string; win_condition?: string }
const FORM_NAME: Record<Variant, string> = { base: "Normal", evo: "Evolution", hero: "Hero" }
const deckName = (p: Pick) => (p.form.variant === "base" ? p.card.key : `${p.card.key}:${p.form.variant}`)

/** Build a deck: each card once; a card with an evolution or a hero form opens a small chooser. */
export function DeckBuilder({ open, onOpenChange, onSaved }: { open: boolean; onOpenChange: (v: boolean) => void; onSaved: () => void }) {
  const { data, error, loading } = useCall<{ cards: BuilderCard[]; rules: DeckRules }>("builder_cards")
  const [picks, setPicks] = useState<Pick[]>([])
  const [chooser, setChooser] = useState<string | null>(null)
  const [q, setQ] = useState("")
  const [name, setName] = useState("")
  const [check, setCheck] = useState<Check | null>(null)
  const [cost, setCost] = useState<number | null>(null)

  useEffect(() => {
    if (picks.length === 0) { setCheck(null); return }
    call<Check>("deck_check", picks.map(deckName)).then(setCheck).catch(() => setCheck(null))
  }, [picks])

  const rules = data?.rules
  const evo = picks.filter((p) => p.form.variant === "evo").length
  const hero = picks.filter((p) => p.form.variant === "hero").length
  const allowed = (v: Variant) => !rules || v === "base" ? true
    : v === "evo" ? evo < rules.evo_max && evo + hero < rules.special_max
      : hero < rules.hero_max && evo + hero < rules.special_max
  const list = useMemo(() => {
    const s = q.trim().toLowerCase()
    return (data?.cards ?? []).filter((c) => (!s || c.name.toLowerCase().includes(s)) && (cost == null || (cost === 7 ? (c.cost ?? 0) >= 7 : c.cost === cost)))
  }, [data, q, cost])
  const add = (card: BuilderCard, form: Form) => {
    if (picks.length >= 8 || picks.some((p) => p.card.key === card.key)) return
    setPicks([...picks, { card, form }])
  }
  const save = async () => {
    try {
      const r = await call<{ error?: string }>("deck_save", name.trim() || picks.slice(0, 2).map((p) => p.card.name).join(" · "), picks.map(deckName))
      if (r.error) { toast.error(r.error); return }
      toast.success("Deck saved in My decks")
      setPicks([]); setName(""); onOpenChange(false); onSaved()
    } catch (e) { toast.error((e as Error).message) }
  }
  const ok = picks.length === 8 && check && check.problems.length === 0

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[92vh] flex-col gap-4 sm:max-w-[1000px]">
        <DialogHeader>
          <DialogTitle>Build a deck</DialogTitle>
          <DialogDescription>Pick 8 cards. Cards with an evolution or a hero form let you choose the form.
            {rules && <> Up to {rules.evo_max} evolutions and {rules.hero_max} heroes, {rules.special_max} together (seen in real decks; not an official rule).</>}</DialogDescription>
        </DialogHeader>

        {/* the 8 slots */}
        <div className="grid grid-cols-4 gap-3 rounded-xl bg-muted/50 p-3 sm:grid-cols-8">
          {Array.from({ length: 8 }, (_, i) => {
            const p = picks[i]
            return (
              <div key={i} className="relative flex h-[104px] items-center justify-center rounded-lg border border-dashed bg-card/60">
                {p ? (
                  <>
                    <CardArt file={p.form.picture} name={p.card.name} cost={p.card.cost} variant={p.form.variant} exact={p.form.exact} verified={p.form.verified} art={p.form.art} size={66} />
                    <button type="button" onClick={() => setPicks(picks.filter((_, j) => j !== i))} aria-label={`Remove ${p.card.name}`}
                      className="absolute -right-1.5 -top-1.5 flex size-5 items-center justify-center rounded-full bg-foreground text-background shadow"><X className="size-3" /></button>
                  </>
                ) : <span className="text-[11px] text-muted-foreground tabular">{i + 1}</span>}
              </div>
            )
          })}
        </div>
        <div className="flex min-h-7 flex-wrap items-center gap-2 text-[12.5px]">
          {check ? <>
            {check.average_elixir != null && <Pill>{check.average_elixir} avg elixir</Pill>}
            {check.cycle != null && <Pill>{check.cycle} cycle</Pill>}
            {check.archetype && <Pill>{check.archetype}{check.win_condition ? ` · ${check.win_condition}` : ""}</Pill>}
            {check.support && <SupportPill level={check.support.level} why={check.support.why} />}
            {check.problems.map((p) => <Pill key={p} tone="bad"><CircleAlert className="size-3.5" />{p}</Pill>)}
            {check.notes.map((p) => <Pill key={p} tone="warn">{p}</Pill>)}
            {picks.length === 8 && check.problems.length === 0 && <Pill tone="good"><CircleCheck className="size-3.5" />Valid deck</Pill>}
          </> : <span className="text-muted-foreground">{picks.length}/8 cards</span>}
        </div>

        {/* the cards: each once */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a card" className="h-9 pl-8" aria-label="Find a card" />
          </div>
          <div className="flex gap-1" role="group" aria-label="Filter by elixir">
            {[null, 1, 2, 3, 4, 5, 6, 7].map((c) => (
              <Button key={String(c)} size="sm" variant={cost === c ? "default" : "outline"} className="h-8 min-w-8 px-2 tabular" onClick={() => setCost(c)}>{c == null ? "All" : c === 7 ? "7+" : c}</Button>
            ))}
          </div>
        </div>
        <ScrollArea className="min-h-0 flex-1 rounded-xl border">
          {error ? <div className="p-4"><ErrorState error={error} /></div> : loading ? <div className="p-4"><Loading rows={4} /></div> : (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(84px,1fr))] gap-x-2 gap-y-3 p-3">
              {list.map((c) => {
                const taken = picks.some((p) => p.card.key === c.key)
                const forms = c.forms.filter((f) => f.variant === "base" || allowed(f.variant))
                const single = c.forms.length === 1
                const tile = (
                  <button type="button" disabled={taken || picks.length >= 8}
                    onClick={single ? () => add(c, c.forms[0]) : undefined}
                    className={cn("group flex flex-col items-center rounded-lg p-1.5 outline-none transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-35",
                      taken && "ring-2 ring-primary/50")}
                    aria-label={`${c.name}${single ? "" : `, ${c.forms.length} forms`}`}>
                    <CardArt file={c.file} name={c.name} cost={c.cost} art={c.forms[0]?.art} size={64} />
                    <span className="mt-1 w-full truncate text-center text-[11.5px]">{c.name}</span>
                    {!single && <span className="mt-0.5 flex gap-0.5">{c.forms.filter((f) => f.variant !== "base").map((f) => <span key={f.variant} className={cn("size-1.5 rounded-full", f.variant === "evo" ? "bg-evo" : "bg-hero")} />)}</span>}
                  </button>
                )
                if (single) return <div key={c.key}>{tile}</div>
                return (
                  <Popover key={c.key} open={chooser === c.key} onOpenChange={(o) => setChooser(o ? c.key : null)}>
                    <PopoverTrigger asChild>{tile}</PopoverTrigger>
                    <PopoverContent className="w-auto p-3" align="center">
                      <div className="mb-2 text-[13px] font-medium">{c.name}</div>
                      <div className="flex gap-2">
                        {c.forms.map((f) => {
                          const can = forms.includes(f)
                          return (
                            <button key={f.variant} type="button" disabled={!can}
                              onClick={() => { add(c, f); setChooser(null) }}
                              className="flex w-[92px] flex-col items-center gap-1 rounded-lg border p-2 transition-colors hover:border-primary hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40">
                              <CardArt file={f.picture} name={c.name} cost={c.cost} variant={f.variant} exact={f.exact} verified={f.verified} art={f.art} size={62} />
                              <span className="mt-1 text-[12px] font-medium">{FORM_NAME[f.variant]}</span>
                              {!f.verified && <span className="text-center text-[10.5px] leading-tight text-warning" title={f.why}>Unverified</span>}
                              {!can && <span className="text-center text-[10.5px] leading-tight text-muted-foreground">slot limit reached</span>}
                            </button>
                          )
                        })}
                      </div>
                      <p className="mt-2 max-w-[300px] text-[11.5px] text-muted-foreground">
                        {c.forms.some((f) => f.variant !== "base" && !f.exact) && "No original picture exists yet for a faded form; the game has it. "}
                        {c.forms.some((f) => !f.verified) && "Unverified forms are never used for automatic play. "}
                        Whether a model plays the form is shown under the deck once it has 8 cards.
                      </p>
                    </PopoverContent>
                  </Popover>
                )
              })}
            </div>
          )}
        </ScrollArea>

        <DialogFooter className="items-center gap-2 sm:justify-between">
          <div className="flex items-center gap-3 text-[12px] text-muted-foreground">
            <FormBadge variant="evo" /> Evolution <FormBadge variant="hero" /> Hero
          </div>
          <div className="flex gap-2">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Deck name" className="h-9 w-56" aria-label="Deck name" />
            <Button variant="outline" onClick={() => setPicks([])} disabled={!picks.length}>Clear</Button>
            <Button onClick={save} disabled={!ok}>Save deck</Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
