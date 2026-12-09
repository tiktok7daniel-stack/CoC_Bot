import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react"
import { createPortal } from "react-dom"
import { animate, motion, useMotionValue, useSpring, useTransform, useVelocity } from "motion/react"
import { toast } from "sonner"
import { ArrowLeftRight, Crown, Link2, Plus, Search, Shuffle, Sparkles, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { CardArt, ErrorState, Loading, Panel } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import { call, inApp } from "@/lib/bridge"
import { ACTIVE, DRAFT, draftFromDeck, emptyDraft, moveCard, readDeckValue, slotForm, type DeckDraft } from "@/lib/deck-workspace"
import { usePlayLanguage } from "@/lib/play-language"
import type { Art, BuilderCard, Variant } from "@/lib/types"

/** A card being carried: what it is, where it came from, and how it is drawn while it follows the pointer. */
type Carry = { key: string; from: number | null; file: string | null; name: string; cost: number | null; variant: Variant
  exact?: boolean; art?: Art | null; w: number; ox: number; oy: number; origin: DOMRect }
type Press = { key: string; from: number | null; el: HTMLElement; sx: number; sy: number }
const spring = { type: "spring", stiffness: 720, damping: 44, mass: 0.55 } as const

export function DeckBuilder({ onSaved, onUse, onDiscard, levels, initialDeck }: {
  onSaved: (id: string) => void; onUse: () => void; onDiscard: () => void; levels?: Record<string, number>
  initialDeck?: { id: string; name: string; cards: string[] } | null
}) {
  const { t } = usePlayLanguage()
  const [draft, setDraft] = useState(() => {
    const saved = readDeckValue<DeckDraft>(DRAFT)
    if (saved) return { ...saved, dirty: saved.dirty ?? true }
    return initialDeck ? draftFromDeck(initialDeck.name, initialDeck.cards, initialDeck.id) : emptyDraft()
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
      const result = await call<{ error?: string; id: string }>("deck_save", name, names, use)
      if (result.error) throw new Error(result.error)
      const saved = { ...draft, name, presetId: result.id, dirty: false }
      localStorage.setItem(DRAFT, JSON.stringify(saved))
      setDraft(saved)
      onSaved(result.id)
      if (use) {
        if (inApp()) await call("use_deck", result.id).catch(() => undefined)
        localStorage.removeItem(ACTIVE)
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
  const remove = (index: number) => update({ ...draft, slots: draft.slots.map((value, i) => i === index ? null : value),
    forms: draft.forms?.map((value, i) => i === index ? null : value) })

  // ---- carrying a card: it is lifted, follows the pointer with a little tilt, and lands in the slot it is dropped on
  const x = useMotionValue(0), y = useMotionValue(0), scale = useMotionValue(1), fade = useMotionValue(1)
  const tilt = useSpring(useTransform(useVelocity(x), [-1600, 0, 1600], [-9, 0, 9], { clamp: true }), { stiffness: 260, damping: 26 })
  const [carry, setCarry] = useState<Carry | null>(null)
  const [over, setOver] = useState<number | "out" | null>(null)
  const [landing, setLanding] = useState<string | null>(null)
  const press = useRef<Press | null>(null)
  const carried = useRef<Carry | null>(null)
  const target = useRef<number | "out" | null>(null)
  const dragged = useRef(false)
  const act = useRef({ assign, remove, picked, variantAt })
  act.current = { assign, remove, picked, variantAt }
  const lift = (event: ReactPointerEvent<HTMLElement>, key: string, from: number | null) => {
    if (event.button !== 0 || carried.current) return
    press.current = { key, from, el: event.currentTarget, sx: event.clientX, sy: event.clientY }
  }
  useEffect(() => {
    const move = (event: PointerEvent) => {
      const p = press.current
      if (!p) return
      if (!carried.current) {
        if (Math.hypot(event.clientX - p.sx, event.clientY - p.sy) < 6) return
        const card = byKey.get(slug(p.key))
        if (!card) { press.current = null; return }
        const figure = (p.el.querySelector("figure") ?? p.el) as HTMLElement
        const origin = figure.getBoundingClientRect()
        const variant = p.from === null ? "base" : act.current.variantAt(card, p.from)
        const form = card.forms.find((value) => value.variant === variant)
        carried.current = { key: card.key, from: p.from, file: form?.picture ?? card.file, name: card.name, cost: card.cost,
          variant, exact: form?.exact, art: form?.art, w: origin.width, ox: p.sx - origin.left, oy: p.sy - origin.top, origin }
        dragged.current = true
        x.jump(origin.left); y.jump(origin.top); scale.jump(1); fade.jump(1)
        animate(scale, 1.1, spring)
        setCarry(carried.current)
        document.documentElement.classList.add("crown-carrying")
      }
      const c = carried.current
      x.set(event.clientX - c.ox); y.set(event.clientY - c.oy)
      const hit = document.elementFromPoint(event.clientX, event.clientY)
      const slot = hit?.closest("[data-drop-slot]")?.getAttribute("data-drop-slot")
      const next = slot != null ? Number(slot) : c.from !== null && hit?.closest("[data-drop-remove]") ? "out" : null
      if (next !== target.current) { target.current = next; setOver(next) }
    }
    const up = async () => {
      press.current = null
      const c = carried.current
      if (!c) return
      const goal = target.current
      carried.current = null; target.current = null; setOver(null)
      window.setTimeout(() => { dragged.current = false })    // the click that ends a drag is ignored, the next one is not
      document.documentElement.classList.remove("crown-carrying")
      if (typeof goal === "number") {
        const box = (document.querySelector(`[data-drop-slot="${goal}"] figure, [data-drop-slot="${goal}"] .crown-slot`) as HTMLElement | null)?.getBoundingClientRect()
        if (box) await Promise.all([animate(x, box.left + (box.width - c.w) / 2, spring), animate(y, box.top, spring), animate(scale, Math.min(1.4, box.width / c.w), spring)])
        setLanding(c.key)
        act.current.assign(c.key, goal)
      } else if (goal === "out" && c.from !== null) {
        await Promise.all([animate(scale, 0.5, { duration: 0.16 }), animate(fade, 0, { duration: 0.16 })])
        act.current.remove(c.from)
      } else {
        await Promise.all([animate(x, c.origin.left, spring), animate(y, c.origin.top, spring), animate(scale, 1, spring)])
      }
      setCarry(null)
      window.setTimeout(() => setLanding(null), 60)
    }
    window.addEventListener("pointermove", move)
    window.addEventListener("pointerup", up)
    window.addEventListener("pointercancel", up)
    return () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up) }
  })
  const clicked = () => { const was = dragged.current; dragged.current = false; return !was }
  const slotName = (index: number) => index < 3 ? names[index] : t("slot ", "الخانة ") + (index + 1)
  const hint = !carry ? null : over === "out" ? t("Drop it here to take it out of the deck.", "سيبه هنا عشان يطلع من الديك.")
    : typeof over === "number" ? (picked[over] && picked[over]!.key !== carry.key
      ? t(`Drop it in the ${slotName(over)} slot to swap with ${picked[over]!.name}.`, `سيبه في خانة ${slotName(over)} عشان يتبدّل مع ${picked[over]!.name}.`)
      : t(`Drop it in the ${slotName(over)} slot.`, `سيبه في خانة ${slotName(over)}.`))
    : carry.from !== null ? t("Drop it on another slot to swap, or on Cards to take it out.", "سيبه على خانة تانية عشان يتبدّل، أو على الكروت عشان يطلع.")
    : t("Drop it on a slot of your deck.", "سيبه على خانة في الديك.")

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
                <div className="relative" data-drop-slot={index}>
                <button type="button" className="crown-slot" data-form={variant} data-empty={!key} aria-pressed={selected === index}
                  data-over={over === index} data-lifted={carry?.from === index}
                  aria-label={label + " " + (index + 1) + (card ? " " + card.name : "")}
                  onPointerDown={(event) => card && lift(event, card.key, index)}
                  onClick={() => { if (clicked()) setSelected(selected === index ? null : index) }}>
                  {card ? <motion.div className="w-full" layoutId={landing === card.key ? undefined : "deck-card-" + card.key}
                    transition={spring}><CardArt key={card.key + variant} file={form?.picture ?? card.file} name={card.name} cost={card.cost}
                    variant={variant} exact={form?.exact} art={form?.art} verified={form?.verified} fluid size={172} className="mx-auto" /></motion.div>
                    : <span className="flex flex-col items-center gap-1.5 text-xs font-medium text-muted-foreground"><span className="crown-slot-empty"><Plus className="size-4" /></span>{key || (index === 0 ? t("Evo slot", "خانة التطور") : index === 1 ? t("Hero slot", "خانة البطل") : t("Empty", "فاضي"))}</span>}
                </button>
                {key && <Button size="icon" variant="secondary" className="absolute right-0 top-0 size-6"
                  aria-label={t("Remove card from slot ", "احذف كارت من الخانة ") + (index + 1)}
                  onClick={() => remove(index)}><X /></Button>}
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
        <p className="min-h-5 text-sm text-muted-foreground" aria-live="polite">{hint ?? t("Drag a card onto a slot to put it in, or onto another card to swap them, also in and out of the Evo and Hero slots. Or choose a slot, then click a card below.", "اسحب كارت على خانة عشان تحطه، أو على كارت تاني عشان يتبدّلوا، حتى في خانات التطور والبطل. أو اختار خانة واضغط على كارت تحت.")}</p>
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
      <Panel className="crown-cards-panel gap-4" data-drop-remove={carry?.from != null ? true : undefined} data-hot={over === "out"}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h2 className="font-semibold">{t("Cards", "الكروت")}</h2>
          <label className="crown-search"><Search className="size-4 shrink-0" aria-hidden />
            <input placeholder={t("Search cards", "دوّر على كارت")} aria-label={t("Search cards", "دوّر على كارت")}
              value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label={t("Card filters", "فلاتر الكروت")}>
            {filters.map(([key, label]) => <button key={key} type="button" className="crown-pill" aria-pressed={kind === key} onClick={() => setKind(key)}>{label}</button>)}
          </div>
          <select className="crown-select" aria-label={t("Elixir cost", "تكلفة الإكسير")} value={cost} onChange={(event) => setCost(event.target.value)}>
            <option value="">{t("Any elixir", "أي تكلفة إكسير")}</option>
            {costs.map((value) => <option key={value} value={value}>{value} {t("elixir", "إكسير")}</option>)}
          </select>
          <span className="ms-auto text-[13px] text-muted-foreground tabular">{data ? filtered.length + " " + t("cards", "كارت") : ""}</span>
        </div>
        {error ? <ErrorState error={error} retry={reload} /> : loading ? <Loading rows={3} /> : <div className="crown-card-grid">
          {filtered.map((card) => {
            const inDeck = picked.some((value) => value?.key === card.key)
            return <button key={card.key} type="button" aria-label={card.name + (inDeck ? " (" + t("in deck", "في الديك") + ")" : "")}
              data-in-deck={inDeck} data-lifted={carry?.from === null && carry.key === card.key} className="crown-card-tile"
              onPointerDown={(event) => lift(event, card.key, null)} onClick={() => { if (clicked()) add(card) }}>
              <div className="relative w-full">
                <CardArt file={card.file} name={card.name} cost={card.cost} size={150} fluid className="mx-auto" />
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
      {carry && createPortal(<motion.div aria-hidden className="crown-carried" style={{ x, y, scale, rotate: tilt, opacity: fade, width: carry.w }}>
        <CardArt file={carry.file} name={carry.name} cost={carry.cost} variant={carry.variant} exact={carry.exact}
          art={carry.art} fluid size={Math.round(carry.w)} />
      </motion.div>, document.body)}
    </div>
  )
}

const slug = (key: string) => key.toLowerCase().replace(/[^a-z0-9]/g, "")
