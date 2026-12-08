import { useState } from "react"
import { toast } from "sonner"
import { ArrowLeftRight, Crown, Link2, Plus, Search, Shuffle, Sparkles, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { CardArt, ErrorState, Loading, Panel } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import { call, inApp } from "@/lib/bridge"
import { ACTIVE, DRAFT, emptyDraft, moveCard, readDeckValue, slotForm, type DeckDraft, type SelectedDeck } from "@/lib/deck-workspace"
import { usePlayLanguage } from "@/lib/play-language"
import type { BuilderCard } from "@/lib/types"

const dragType = "application/x-crownlab-card"

export function DeckBuilder({ onSaved, onUse, onDiscard, levels }: {
  onSaved: (id: string) => void; onUse: () => void; onDiscard: () => void; levels?: Record<string, number>
}) {
  const { t } = usePlayLanguage()
  const [draft, setDraft] = useState(() => {
    const saved = readDeckValue<DeckDraft>(DRAFT)
    return saved ? { ...saved, dirty: saved.dirty ?? true } : emptyDraft()
  })
  const [selected, setSelected] = useState<number | null>(null)
  const [query, setQuery] = useState("")
  const [kind, setKind] = useState("")
  const [cost, setCost] = useState("")
  const [pending, setPending] = useState(false)
  const { data, error, loading, reload } = useCall<{ cards: BuilderCard[] }>("builder_cards")
  const cards = data?.cards ?? []
  const byKey = new Map(cards.map((card) => [slug(card.key), card]))
  const picked = draft.slots.map((key) => key ? byKey.get(slug(key)) : undefined)
  const update = (next: DeckDraft) => {
    const edited = { ...next, dirty: true }
    localStorage.setItem(DRAFT, JSON.stringify(edited))
    setDraft(edited)
  }
  const assign = (key: string, index: number) => {
    const source = draft.slots.findIndex((value) => value && slug(value) === slug(key))
    const slots = source >= 0 ? moveCard(draft.slots, source, index)
      : draft.slots.map((value, i) => i === index ? key : value)
    const forms = draft.forms?.map((form, i) => i === index || i === source ? null : form)
    if (source !== index) update({ ...draft, slots, forms })
    setSelected(null)
  }
  const add = (card: BuilderCard) => {
    const empty = draft.slots.indexOf(null)
    if (selected !== null || empty >= 0) assign(card.key, selected ?? empty)
  }
  const variantAt = (card: BuilderCard, index: number) => draft.forms?.[index] ?? slotForm(card, index, draft.flex)
  const deckCards = () => picked.flatMap((card, index) => {
    if (!card) return []
    const form = variantAt(card, index)
    return [form === "base" ? card.key : card.key + ":" + form]
  })
  const copy = async () => {
    try {
      const { copy_url } = await call<{ copy_url: string | null }>("deck_pictures", deckCards())
      if (!copy_url) return
      if (inApp()) await call("copy", copy_url)
      else await navigator.clipboard.writeText(copy_url)
      toast.success(t("Deck link copied", "رابط الديك اتنسخ"))
    } catch (e) { toast.error((e as Error).message) }
  }
  const save = async (use: boolean) => {
    if (pending || picked.some((card) => !card)) return
    const names = deckCards()
    const name = draft.name.trim() || picked.slice(0, 2).map((card) => card!.name).join(" · ")
    setPending(true)
    try {
      const result = await call<{ error?: string; id: string }>("deck_save", name, names)
      if (result.error) throw new Error(result.error)
      const saved = { ...draft, name, presetId: result.id, dirty: false }
      localStorage.setItem(DRAFT, JSON.stringify(saved))
      setDraft(saved)
      onSaved(result.id)
      if (use) {
        const used = await call<{ deck_set: boolean }>("use_deck", result.id).catch(() => null)
        const active: SelectedDeck = { name, cards: names, playable: Boolean(used?.deck_set) }
        localStorage.setItem(ACTIVE, JSON.stringify(active))
        onUse()
      } else {
        toast.success(t("Deck saved", "الديك اتحفظ"))
      }
    } catch (e) {
      toast.error(t("Save failed", "الحفظ فشل"), { description: (e as Error).message })
    } finally { setPending(false) }
  }
  const filters = [
    ["", t("All", "الكل")],
    ["troop", t("Troops", "وحدات")],
    ["spell", t("Spells", "تعويذات")],
    ["building", t("Buildings", "مباني")],
    ["evo", t("Has Evo", "له تطور")],
    ["hero", t("Hero cards", "له بطل")],
  ]
  const supports = (card: BuilderCard, form: "evo" | "hero") => card.forms.some((value) => value.variant === form && value.verified)
  const costs = [...new Set(cards.flatMap((card) => card.cost == null ? [] : [card.cost]))].sort((a, b) => a - b)
  const filtered = cards.filter((card) => {
    const category = !kind || (kind === "evo" || kind === "hero" ? supports(card, kind) : card.kind?.toLowerCase() === kind)
    return category && (!cost || String(card.cost) === cost) && card.name.toLowerCase().includes(query.trim().toLowerCase())
  })
  const pickedCosts = picked.flatMap((card) => card?.cost == null ? [] : [card.cost]).sort((a, b) => a - b)
  const average = pickedCosts.length ? (pickedCosts.reduce((sum, cost) => sum + cost, 0) / pickedCosts.length).toFixed(1) : "–"
  const cycle = pickedCosts.length >= 4 ? pickedCosts.slice(0, 4).reduce((sum, cost) => sum + cost, 0) : "–"
  const empty = picked.filter((card) => !card).length
  const names = [t("Evo", "تطور"), t("Hero", "بطل"), t("Evo or Hero", "تطور أو بطل")]

  return (
    <div className="space-y-5">
      <Panel className="gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="min-w-0 break-words font-semibold">{draft.name || t("Deck editor", "محرر الديك")}</h2>
            {draft.dirty && <span className="rounded-full bg-primary/10 px-2 py-1 text-xs text-primary">{t("Unsaved changes", "تعديلات غير محفوظة")}</span>}
          </div>
          <Input className="w-full sm:w-64" placeholder={t("Deck name", "اسم الديك")} aria-label={t("Deck name", "اسم الديك")}
            value={draft.name} onChange={(event) => update({ ...draft, name: event.target.value })} />
        </div>
        <div className="crown-deck-grid" dir="ltr">
          {draft.slots.map((key, index) => {
            const card = picked[index]
            const variant = card ? variantAt(card, index) : "base"
            const form = card?.forms.find((value) => value.variant === variant)
            const canSwitch = index === 2 && card?.forms.some((value) => value.variant === "evo" && value.verified)
              && card.forms.some((value) => value.variant === "hero" && value.verified)
            const label = names[index] ?? t("Regular", "عادي")
            return <div key={index} className="min-w-0">
              <div className="relative mt-3">
                {index < 3 && <span data-slot-kind={["evo", "hero", "flex"][index]} className="crown-slot-label">
                  {index === 0 ? <Sparkles aria-hidden /> : index === 1 ? <Crown aria-hidden /> : <Shuffle aria-hidden />}{label}</span>}
                <div className="relative" onDragOver={(event) => { if (event.dataTransfer.types.includes(dragType)) event.preventDefault() }}
                onDrop={(event) => {
                  event.preventDefault()
                  const value = event.dataTransfer.getData(dragType)
                  if (value && byKey.has(slug(value))) assign(value, index)
                }}>
                <button type="button" className="crown-slot" data-form={variant} data-empty={!key} aria-pressed={selected === index}
                  aria-label={label + " " + (index + 1) + (card ? " " + card.name : "")}
                  draggable={Boolean(card)} onDragStart={(event) => { if (card) event.dataTransfer.setData(dragType, card.key) }}
                  onClick={() => setSelected(selected === index ? null : index)}>
                  {card ? <CardArt key={card.key + variant} file={form?.picture ?? card.file} name={card.name} cost={card.cost}
                    variant={variant} exact={form?.exact} art={form?.art} verified={form?.verified} fluid size={172} gameCost />
                    : <span className="flex flex-col items-center gap-1.5 text-xs font-medium text-muted-foreground"><span className="crown-slot-empty"><Plus className="size-4" /></span>{key || (index === 0 ? t("Evo slot", "خانة التطور") : index === 1 ? t("Hero slot", "خانة البطل") : t("Empty", "فاضي"))}</span>}
                </button>
                {key && <Button size="icon" variant="secondary" className="absolute right-0 top-0 size-6"
                  aria-label={t("Remove card from slot ", "احذف كارت من الخانة ") + (index + 1)}
                  onClick={() => update({ ...draft, slots: draft.slots.map((value, i) => i === index ? null : value),
                    forms: draft.forms?.map((value, i) => i === index ? null : value) })}><X /></Button>}
                </div>
              </div>
              {card && <p className="mt-2 text-center text-[13px] font-medium [overflow-wrap:anywhere]">{card.name}
                {levels?.[card.key] != null && <span className="block text-xs text-muted-foreground">{t("Level", "مستوى")} {levels[card.key]}</span>}
              </p>}
              {index === 2 && variant !== "base" && <div className="mt-1 flex justify-center">
                {canSwitch ? <Button size="sm" variant="outline" aria-label={t("Switch Evo or Hero", "بدّل التطور والبطل")}
                  onClick={() => update({ ...draft, forms: draft.forms?.map((value, i) => i === index ? null : value),
                    flex: variant === "evo" ? "hero" : "evo" })}><ArrowLeftRight />{variant === "evo" ? names[0] : names[1]}</Button>
                  : <span className="rounded-md border px-2 py-1 text-center text-xs font-medium text-muted-foreground">{variant === "evo" ? t("Evo only", "تطور فقط") : t("Hero only", "بطل فقط")}</span>}
              </div>}
            </div>
          })}
        </div>
        <p className="text-sm text-muted-foreground">{t("Drag a card up from Cards or choose a slot and click a card.", "اسحب كارت لفوق من الكروت، أو اختار خانة واضغط على كارت.")}</p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t pt-3 text-xs text-muted-foreground">
          <span><b className="me-1 text-foreground">{average}</b>{t("Avg elixir", "متوسط الإكسير")}</span>
          <span><b className="me-1 text-foreground">{cycle}</b>{t("4-card cycle", "دورة ٤ كروت")}</span>
          {empty > 0 && <span>{empty} {t("empty", "فاضي")}</span>}
        </div>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" disabled={empty > 0} onClick={() => void copy()}><Link2 />{t("Copy deck link", "انسخ رابط الديك")}</Button>
          <Button variant="ghost" disabled={!draft.dirty} onClick={onDiscard}>{t("Discard", "الغي التعديلات")}</Button>
          <Button variant="outline" disabled={pending || picked.some((card) => !card)} onClick={() => void save(false)}>{t("Save as preset", "احفظ كديك شخصي")}</Button>
          <Button disabled={pending || picked.some((card) => !card)} onClick={() => void save(true)}>{t("Save and use", "احفظ واستخدم")}</Button>
        </div>
      </Panel>
      <Panel className="gap-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold">{t("Cards", "الكروت")}</h2>
          <span className="text-sm text-muted-foreground">{data ? filtered.length + " " + t("cards", "كارت") : ""}</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative flex min-w-40 flex-1 items-center"><Search className="pointer-events-none absolute start-3 size-4" />
            <Input className="ps-9" placeholder={t("Search cards", "دوّر على كارت")} aria-label={t("Search cards", "دوّر على كارت")}
              value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>

          <select className="rounded-md border bg-background p-2 text-sm" aria-label={t("Elixir cost", "تكلفة الإكسير")} value={cost} onChange={(event) => setCost(event.target.value)}>
            <option value="">{t("Any elixir", "أي تكلفة إكسير")}</option>
            {costs.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </div>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label={t("Card filters", "فلاتر الكروت")}>
          {filters.map(([key, label]) => <Button key={key} type="button" variant={kind === key ? "default" : "outline"} size="sm"
            aria-pressed={kind === key} onClick={() => setKind(key)}>{label}</Button>)}
        </div>
        {error ? <ErrorState error={error} retry={reload} /> : loading ? <Loading rows={3} /> : <div className="grid grid-cols-[repeat(auto-fill,minmax(92px,1fr))] gap-x-2 gap-y-3">
          {filtered.map((card) => {
            const inDeck = picked.some((value) => value?.key === card.key)
            return <button key={card.key} type="button" draggable aria-label={card.name + (inDeck ? " (" + t("in deck", "في الديك") + ")" : "")}
              data-in-deck={inDeck} className="crown-card-tile"
              onDragStart={(event) => event.dataTransfer.setData(dragType, card.key)} onClick={() => add(card)}>
              <div className="relative w-full">
                <CardArt file={card.file} name={card.name} cost={card.cost} size={150} fluid gameCost className="mx-auto" />
                <span className="absolute right-0.5 top-0.5 flex gap-1">
                  {supports(card, "evo") && <span title="Evo" className="crown-form-dot" data-form="evo" />}
                  {supports(card, "hero") && <span title="Hero" className="crown-form-dot" data-form="hero" />}
                </span>
                {inDeck && <span className="absolute inset-x-0 top-1/2 flex -translate-y-1/2 justify-center">
                  <span className="rounded-full bg-foreground/80 px-2 py-0.5 text-[11px] font-semibold text-background shadow">{t("In deck", "في الديك")}</span></span>}
              </div>
              <span className="w-full truncate text-[12.5px] font-medium" title={card.name}>{card.name}</span>
              {levels?.[card.key] != null && <span className="text-[11px] font-medium text-muted-foreground">{t("Level", "مستوى")} {levels[card.key]}</span>}
            </button>
          })}
          {!filtered.length && <p className="col-span-full text-sm text-muted-foreground">{t("No cards match.", "مفيش كروت مطابقة.")}</p>}
        </div>}
      </Panel>
    </div>
  )
}

const slug = (key: string) => key.toLowerCase().replace(/[^a-z0-9]/g, "")
