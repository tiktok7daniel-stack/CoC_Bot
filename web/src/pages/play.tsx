import { useMemo, useState } from "react"
import { motion } from "motion/react"
import { toast } from "sonner"
import { ArrowRight, Check, ChevronDown, CircleDot, Copy, ExternalLink, Handshake, Medal, Pencil, Play as PlayIcon, Shield, Square, Swords, Ticket, Trophy, Users, Zap } from "lucide-react"
import { Button } from "@/components/ui/button"
import { CardArt, Dot, Empty, ErrorState, Loading, Panel } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { ACTIVE, DRAFT, editDeck, readDeckValue, type SelectedDeck } from "@/lib/deck-workspace"
import { usePlayLanguage } from "@/lib/play-language"
import { useCall } from "@/lib/use-call"
import type { DeckPicture } from "@/lib/types"
import type { BestDeck } from "@/components/cf/best-decks"
import type { PageKey } from "@/lib/nav"

const modes = [
  ["friendly", "Friendly Battle", "مباراة ودية", "Play a friend", "العب مع صديق", Handshake],
  ["current", "Current Mode", "الوضع الحالي", "Whatever is open in game", "الوضع المفتوح في اللعبة", Zap],
  ["ladder", "Seasonal Trophy Road", "طريق الكؤوس الموسمي", "Trophies", "كؤوس", Trophy],
  ["ranked", "Ranked", "المصنّف", "Medals", "ميداليات", Medal],
  ["classic", "Classic Challenge", "التحدي الكلاسيكي", "Entry fee", "رسوم دخول", Ticket],
  ["grand", "Grand Challenge", "التحدي الكبير", "Entry fee", "رسوم دخول", Shield],
  ["one", "Classic 1v1", "كلاسيكي 1 ضد 1", "Casual", "لعب عادي", Swords],
  ["two", "2v2", "2 ضد 2", "Coming soon", "قريبًا", Users],
  ["training", "Training Camp", "معسكر التدريب", "Practice against a trainer", "تمرّن ضد مدرّب", Shield],
] as const
const MODE = "crownlab-play-mode"
const CONFIRM = "crownlab-confirmed-deck"
type Pics = { pictures: DeckPicture[]; average_elixir: number | null; copy_url: string | null }

async function act(name: string, ...args: unknown[]) {
  try {
    const result = await call<{ error?: string }>(name, ...args)
    if (result?.error) throw new Error(result.error)
    return true
  } catch (error) {
    toast.error((error as Error).message)
    return false
  }
}

export default function Play({ go }: { go: (p: PageKey) => void }) {
  const { state, app, refresh } = useApp()
  const { rtl, t } = usePlayLanguage()
  const [expanded, setExpanded] = useState(false)
  const [active] = useState(() => readDeckValue<SelectedDeck>(ACTIVE))
  const [chosen, setChosen] = useState(() => localStorage.getItem(MODE))
  const [confirmed, setConfirmed] = useState(() => localStorage.getItem(CONFIRM))
  const backend = state?.decks.find((deck) => deck.index === state.deck_index)
  const deck = active ?? backend
  const cards = deck?.cards ?? []
  const { data, error, loading } = useCall<Pics>("deck_pictures", cards)
  const best = useCall<{ decks: BestDeck[] }>("best_decks", "1v1")
  const ranked = useMemo(() => cards.length === 8 ? best.data?.decks.find((d) => signature(d.cards) === signature(cards)) : undefined, [best.data, cards])
  const mode = modes.find(([key]) => key === chosen) ?? (state?.modes[state.mode_index]?.key === "ladder" ? modes[2] : modes[8])
  const [key, en, ar, descEn, descAr, Icon] = mode
  const busy = Boolean(state?.running || state?.analyzing)
  const supported = state?.modes.find((entry) => entry.key === key)
  const runtimeDeck = !active || (active.playable && signature(active.cards) === signature(backend?.cards ?? []))
  const receipt = JSON.stringify([state?.account, state?.device, cards])
  const isConfirmed = confirmed === receipt
  const canConfirm = Boolean(state?.device && cards.length === 8)
  const selectMode = (next: string) => {
    localStorage.setItem(MODE, next)
    setChosen(next)
    setExpanded(false)
  }
  const start = async () => {
    if (!supported || !runtimeDeck || !state?.can_start) return
    await act("start_play", cards, supported.key)
    refresh()
  }
  if (app && !state) return <Loading rows={5} />

  return (
    <div dir={rtl ? "rtl" : "ltr"} className="crown-deck-workspace space-y-5">
      <h1 className="text-[22px] font-semibold tracking-[-0.01em]">{t("Play", "اللعب")}</h1>
      <Panel className="crown-play-bar gap-3" >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 items-center gap-3">
            <span className="rounded-lg bg-primary/10 p-2 text-primary" aria-hidden><Icon className="size-5" /></span>
            <div className="min-w-0">
              <h2 className="truncate text-[16px] font-semibold">{t(en, ar)}{deck && <span className="font-medium text-muted-foreground"> · <bdi>{deck.name}</bdi></span>}</h2>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
                <Dot tone={state?.device ? "good" : app ? "bad" : "idle"} pulse={busy} />
                {state?.device ? <><bdi>{state.device.emulator} #{state.device.index}</bdi><span>{busy ? t("Session active", "الجلسة شغالة") : t("Device selected", "الجهاز متحدد")}</span></>
                  : <span>{t("No emulator chosen", "مفيش محاكي متحدد")}</span>}
                {!state?.device && <button type="button" className="crown-link" disabled={busy} onClick={() => go("setup")}>{t("Open setup", "افتح الإعداد")}<ArrowRight className="size-3.5" /></button>}
                {isConfirmed && <span className="crown-chip" data-tone="good"><Check className="size-3" />{t("Deck confirmed", "الديك متأكد")}</span>}
              </div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {busy ? <Button size="lg" variant="outline" onClick={() => act("stop")}><Square />{t("Stop", "إيقاف")}</Button> : <>
              <Button variant="ghost" disabled={!state?.can_record} title={t("Save a live observation log", "احفظ سجل مراقبة مباشر")} onClick={() => act("record_screen")}><CircleDot />{t("Just record", "سجّل بس")}</Button>
              <Button size="lg" className="crown-cta min-w-36" disabled={!state?.can_start || !supported || !runtimeDeck} onClick={start}><PlayIcon className="fill-current" />{t("Start", "ابدأ")}</Button>
            </>}
          </div>
        </div>
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {busy ? (state?.status || t("Session running", "الجلسة شغالة"))
            : !runtimeDeck ? t("No compatible live model is selected for this deck.", "مفيش موديل لعب مباشر مناسب للديك ده.")
            : !supported && app ? t("Crownlab has no Start action for this mode yet.", "الوضع ده لسه ملوش زر تشغيل في Crownlab.")
            : app && !state?.can_start ? state?.start_reason || state?.model_problem : ""}
        </p>
      </Panel>

      <h2 className="crown-eyebrow">{t("Deck", "الديك")}</h2>
      <Panel className="crown-play-deck gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            {ranked && <span className="crown-rank" title={t("Rank in the simulator tests", "الترتيب في اختبارات المحاكي")}>{t("Sim", "محاكي")} #{ranked.rank}</span>}
            <div className="min-w-0">
              <div className="truncate text-[17px] font-semibold">{deck ? <bdi>{deck.name}</bdi> : t("No deck chosen", "مفيش ديك متختار")}</div>
              {deck && <div className="flex flex-wrap items-baseline gap-x-3 text-[13.5px] text-muted-foreground">
                {ranked?.archetype && <span>{ranked.archetype}</span>}
                {ranked?.tests && <span><b className="text-[15px] font-semibold text-foreground tabular">{Math.round(ranked.tests.winRate * 100)}%</b> {t("in tests", "في الاختبارات")}</span>}
                {!loading && data?.average_elixir != null && <span><b className="text-[15px] font-semibold text-foreground tabular">{data.average_elixir}</b> {t("elixir", "إكسير")}</span>}
              </div>}
            </div>
          </div>
          <Button variant="outline" onClick={() => go("decks")}>{t("Change", "غيّر")}</Button>
        </div>
        {deck ? error ? <ErrorState error={error} /> : loading || !data ? <Loading rows={2} /> :
          <div className="crown-deck-grid" dir="ltr">
            {Array.from({ length: 8 }, (_, index) => {
              const card = data.pictures[index]
              return <motion.div key={index} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: index * 0.02, duration: 0.16, ease: [0.22, 1, 0.36, 1] }} className="min-w-0">
                <div className="crown-slot crown-play-slot" data-form={card?.variant ?? "base"}>
                  {card ? <CardArt key={card.card} file={card.file} name={card.name} cost={card.cost} variant={card.variant} exact={card.exact}
                    verified={card.verified} art={card.art} fluid size={172} gameCost className="mx-auto" /> : <span aria-label={t("Empty", "فاضي")}>+</span>}
                </div>
                {card && <p className="mt-1.5 truncate text-center text-[13px] font-medium" title={card.name}>{card.name}</p>}
              </motion.div>
            })}
          </div> : <Empty title={app ? t("Choose a deck", "اختار ديك") : t("Play runs inside Crownlab", "اللعب متاح جوه Crownlab")}>
            {t("Pick a saved deck in Decks.", "اختار ديك محفوظ من صفحة الديكات.")}
          </Empty>}
        <div className="crown-play-confirm">
          <p className="mb-2 flex items-center gap-2 text-[13.5px] text-muted-foreground"><Dot tone={isConfirmed ? "good" : "idle"} />{isConfirmed ? t("You confirmed this deck for this device.", "أكّدت الديك للجهاز ده.") : t("Set the deck in the game and confirm it here.", "ركّب الديك في اللعبة وأكّده هنا.")}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="ghost" disabled={loading || !data?.copy_url} onClick={async () => {
              if (app ? await act("copy", data?.copy_url) : await navigator.clipboard.writeText(data!.copy_url!).then(() => true, () => false)) toast.success(t("Deck link copied", "رابط الديك اتنسخ"))
            }}><Copy />{t("Copy link", "انسخ الرابط")}</Button>
            <Button variant="ghost" disabled={busy || !canConfirm || !data?.copy_url} onClick={() => act("open_game_deck", cards)}><ExternalLink />{t("Open in game", "افتح في اللعبة")}</Button>
            <Button variant="ghost" disabled={!deck} onClick={() => {
              if (localStorage.getItem(DRAFT) && !window.confirm(t("Replace the unsaved draft?", "تستبدل المسودة اللي لسه ما اتحفظتش؟"))) return
              editDeck(deck!.name, cards)
              go("decks")
            }}><Pencil />{t("Edit cards", "عدّل الكروت")}</Button>
            <Button variant="outline" disabled={busy || !canConfirm} onClick={() => { localStorage.setItem(CONFIRM, receipt); setConfirmed(receipt) }}>{t("Confirm deck", "أكّد الديك")}</Button>
          </div>
        </div>
      </Panel>

      <Panel className="gap-4">
        <h2 className="text-sm font-semibold text-muted-foreground">{t("Mode", "الوضع")}</h2>
        <div className="flex flex-wrap items-center gap-3">
          <span className="rounded-lg bg-primary/10 p-2 text-primary"><Icon className="size-5" /></span>
          <div className="flex-1"><div className="font-semibold">{t(en, ar)}</div><p className="text-sm text-muted-foreground">{t(descEn, descAr)}</p></div>
          <Button variant="outline" aria-expanded={expanded} aria-controls="match-modes" onClick={() => setExpanded(!expanded)}>{t("Change mode", "غيّر الوضع")}<ChevronDown /></Button>
        </div>
        {expanded && <div id="match-modes" className="space-y-2">
          <div className="crown-mode-grid">
            {modes.slice(0, 8).map(([id, name, arabic, short, shortAr, ModeIcon]) =>
              <button type="button" className="crown-mode" key={id} aria-pressed={key === id} disabled={busy || id === "two"} onClick={() => selectMode(id)}>
                <ModeIcon className="size-5 shrink-0" /><span><b className="block">{t(name, arabic)}</b><span className="text-sm text-muted-foreground">{t(short, shortAr)}</span></span>
              </button>)}
          </div>
          <Button variant="ghost" disabled={busy} onClick={() => selectMode("training")}>{t("Training Camp", "معسكر التدريب")}</Button>
        </div>}
      </Panel>
    </div>
  )
}

const signature = (cards: string[]) => cards.map((card) => card.toLowerCase()
  .replace(/[-_:](ev[12]|evo)$/, ":evo").replace(/[-_]hero$/, ":hero").replace(/[-_ ]/g, "")).sort().join(",")
