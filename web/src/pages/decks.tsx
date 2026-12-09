import { useMemo, useState } from "react"
import { toast } from "sonner"
import { Copy, Heart, Link2, Plus, Search, Trash2, GraduationCap, Play as PlayIcon } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { Panel, PageHeader, Pill, Seg, SupportPill, ErrorState } from "@/components/cf/kit"
import { DeckBuilder } from "@/components/cf/deck-builder"
import { BestDecks } from "@/components/cf/best-decks"
import { PlayerCardsPanel, type PlayerCards } from "@/components/cf/player-cards"
import { useApp } from "@/lib/app-state"
import { ACTIVE, DRAFT, editDeck, readDeckValue, type DeckDraft } from "@/lib/deck-workspace"
import { usePlayLanguage } from "@/lib/play-language"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { Deck } from "@/lib/types"
import type { PageKey } from "@/lib/nav"

const LABEL_TONE: Record<string, "good" | "info" | "idle" | "warn"> = { Trained: "good", Compatible: "info", Simulation: "info", Custom: "idle", Untested: "warn" }
const SOURCE: Record<string, string> = { model: "Model deck", meta: "Archived meta", archive: "Archived pro replays", featured: "Archived featured", custom: "My deck", simulation: "CRForge / FirstLight" }
type Choice = Pick<Deck, "id" | "name" | "cards">

export default function Decks({ go }: { go: (p: PageKey) => void }) {
  const { rtl, t } = usePlayLanguage()
  const { app, state } = useApp()
  const [section, setSection] = useState("mine")
  const [query, setQuery] = useState("")
  const [filter, setFilter] = useState("everything")
  const [presetId, setPresetId] = useState(() => readDeckValue<DeckDraft>(DRAFT)?.presetId ?? state?.active_deck?.id ?? "")
  const [editorKey, setEditorKey] = useState(0)
  const [bestPicked, setBestPicked] = useState("")
  const [importing, setImporting] = useState(false)
  const [profile, setProfile] = useState<PlayerCards | null>(null)
  const [rankOwnedDecks, setRankOwnedDecks] = useState(false)
  const [restored, setRestored] = useState(() => {
    const draft = readDeckValue<DeckDraft>(DRAFT)
    return Boolean(draft && draft.dirty !== false)
  })
  const { data: choices, error, loading, reload } = useCall<Choice[]>("deck_choices", query, filter)
  const shownChoices = useMemo(() => {
    if (!rankOwnedDecks || !profile || !choices) return choices
    return choices.map((choice) => {
      const known = choice.cards.flatMap((card) => {
        const name = card.replace(/[-_:](hero|ev[12]|evo|evolution)$/i, "").toLowerCase().replace(/[^a-z0-9]/g, "")
        const level = profile.levels[name]
        return level == null ? [] : [level]
      })
      return { choice, coverage: known.length, total: known.reduce((sum, level) => sum + level, 0) }
    }).sort((a, b) => b.coverage - a.coverage || b.total - a.total).map(({ choice }) => choice)
  }, [choices, profile, rankOwnedDecks])
  const { data: preset, reload: reloadPreset } = useCall<Deck | null>("deck_details", presetId)
  const pick = (choice?: Choice) => {
    const draft = readDeckValue<DeckDraft>(DRAFT)
    if (draft && draft.dirty !== false && !window.confirm(t("Replace the unsaved draft?", "تستبدل المسودة اللي لسه ما اتحفظتش؟"))) return
    loadEditor(choice?.name, choice?.cards, choice?.id)
  }
  const loadEditor = (name?: string, cards?: string[], id?: string) => {
    if (name && cards) editDeck(name, cards, id)
    else localStorage.removeItem(DRAFT)
    setPresetId(id ?? "")
    setRestored(false)
    setEditorKey((key) => key + 1)
  }
  const editProfileDeck = (scanned: PlayerCards) =>
    loadEditor(t("Current deck", "الديك الحالي") + " · " + (scanned.name || scanned.tag), scanned.deck)
  const loadProfileDeck = () => {
    const draft = readDeckValue<DeckDraft>(DRAFT)
    if (draft && draft.dirty !== false && !window.confirm(t("Replace the unsaved draft?", "تستبدل المسودة اللي لسه ما اتحفظتش؟"))) return
    if (profile) editProfileDeck(profile)
  }
  const scanned = (result: PlayerCards) => {
    setProfile(result)
    const draft = readDeckValue<DeckDraft>(DRAFT)
    if ((!draft || draft.dirty === false) && result.deck.length === 8 && !result.ambiguous) editProfileDeck(result)
  }

  return (
    <div className="crown-deck-workspace space-y-4" dir={rtl ? "rtl" : "ltr"}>
      <PageHeader title={t("Decks", "الديكات")} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Seg label={t("Deck sections", "أقسام الديكات")} value={section} set={setSection}
          items={[{ k: "mine", n: t("My Deck", "ديكاتي") }, { k: "best", n: t("Best decks", "أفضل الديكات") }]} />
        <Button size="sm" variant="outline" onClick={() => setImporting(true)}><Link2 />{t("Paste Deck", "الصق ديك")}</Button>
      </div>
      {section === "mine" && <>
        {restored && <div role="status" className="crown-draft-notice rounded-xl border p-4">
          <p className="font-semibold">{t("Your unsaved changes are back", "رجّعنا تعديلاتك اللي لسه ما اتحفظتش")}</p>
          <p className="mt-1 text-sm text-muted-foreground">{t("Save your draft or discard it to return to the saved deck.", "احفظ المسودة أو الغيها عشان ترجع للديك المحفوظ.")}</p>
        </div>}
        <Panel className="gap-3">
          <h2 className="font-semibold">{t("Deck library", "مكتبة الديكات")} <span className="text-sm text-muted-foreground">{choices?.length ?? ""}</span></h2>
          <div className="grid gap-2 sm:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_auto]">
            <label className="flex min-w-0 flex-col gap-1 text-xs font-medium">
              {t("Choose a deck", "اختار ديك")}
              <select className="h-9 min-w-0 rounded-md border bg-background px-2 text-sm" disabled={!choices?.length}
                value={choices?.some((choice) => choice.id === presetId) ? presetId : ""}
                onChange={(event) => {
                  const choice = choices?.find((row) => row.id === event.target.value)
                  if (choice) pick(choice)
                }}>
                <option value="" disabled>{loading ? t("Loading decks…", "جاري تحميل الديكات…") : t("Select a deck to edit", "اختار ديك للتعديل")}</option>
                {shownChoices?.map((choice) => <option key={choice.id} value={choice.id}>{choice.name}</option>)}
              </select>
            </label>
            <label className="relative flex min-w-0 flex-col gap-1 text-xs font-medium">
              {t("Search decks", "دوّر على ديك")}
              <Search className="pointer-events-none absolute bottom-2.5 start-2.5 size-4" aria-hidden />
              <Input className="ps-8" value={query} onChange={(event) => setQuery(event.target.value)} />
            </label>
            <label className="flex min-w-0 flex-col gap-1 text-xs font-medium">
              {t("Deck source", "مصدر الديك")}
              <select className="h-9 min-w-0 rounded-md border bg-background px-2 text-sm" value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="everything">{t("All decks", "كل الديكات")}</option>
                <option value="custom">{t("My decks", "ديكاتي")}</option>
                <option value="Trained">{t("Trained", "متدرّب")}</option>
                <option value="Simulation">{t("Simulation", "محاكاة")}</option>
                <option value="favorites">{t("Favourites", "المفضلة")}</option>
                <option value="archived">{t("Archived", "الأرشيف")}</option>
              </select>
            </label>
          </div>
          {error && <ErrorState error={error} retry={reload} />}
          {!loading && choices?.length === 0 && <p className="text-sm text-muted-foreground">{t("No decks match.", "مفيش ديكات مطابقة.")}</p>}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => pick()}><Plus />{t("New preset", "ديك جديد")}</Button>
          </div>
          <PlayerCardsPanel app={app} profile={profile} onScanned={scanned} onEdit={loadProfileDeck} />
          {profile && <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={rankOwnedDecks} onChange={(event) => setRankOwnedDecks(event.target.checked)} />
            {t("Rank decks by my card levels", "رتّب الديكات حسب مستويات كروتي")}
          </label>}
          {preset?.id === presetId && <details>
            <summary className="cursor-pointer text-sm text-muted-foreground">{t("Selected deck details", "تفاصيل الديك المختار")}</summary>
            <DeckActions d={preset} reload={() => { reload(); reloadPreset() }} go={go} />
          </details>}
        </Panel>
        <DeckBuilder key={editorKey} levels={profile?.levels}
          initialDeck={presetId ? state?.active_deck : null}
          onDiscard={() => loadEditor(preset?.name, preset?.cards, preset?.id)}
          onSaved={(id) => { setPresetId(id); setRestored(false); reload() }} onUse={() => go("play")} />
        <Button variant="link" onClick={() => go("cards")}>{t("Open card stats and provenance", "افتح إحصائيات ومصادر الكروت")}</Button>
      </>}
      {section === "best" && <BestDecks selected={bestPicked} onPick={(d) => {
        const draft = readDeckValue<DeckDraft>(DRAFT)
        if (draft && draft.dirty !== false && !window.confirm(t("Replace the unsaved draft?", "تستبدل المسودة اللي لسه ما اتحفظتش؟"))) return
        setBestPicked(d.id)
        loadEditor(d.title, d.cards)
        setSection("mine")
        document.getElementById("main")?.scrollTo({ top: 0, behavior: "smooth" })
      }} />}
      <ImportDialog open={importing} onOpenChange={setImporting} onSaved={() => { setSection("mine"); setFilter("custom"); setQuery(""); reload() }} />
    </div>
  )
}

function DeckActions({ d, reload, go }: { d: Deck; reload: () => void; go: (p: PageKey) => void }) {
  const { app, refresh } = useApp()
  const { t } = usePlayLanguage()
  const playable = d.support.level === "Fully Supported" || d.support.level === "Experimentally Supported"
  const run = async (name: string, ...args: unknown[]) => {
    try { return await call<{ error?: string; note?: string; deck?: string; deck_set?: boolean }>(name, ...args) } catch (e) { toast.error((e as Error).message) }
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
      <div className="flex flex-wrap items-center gap-2 border-t pt-3">
        <div className="mr-auto flex flex-wrap gap-1.5">
          {d.label && <Pill tone={LABEL_TONE[d.label] ?? "idle"}>{d.label}</Pill>}
          {sources.map((s) => <Pill key={s}>{s}</Pill>)}
          {d.check.notes.length > 0 && <Pill tone="warn" title={d.check.notes.join("\n")}>Form not verified</Pill>}
        </div>
        <IconAction label="Copy deck link" onClick={async () => { await (app ? run("copy", d.copy_url) : navigator.clipboard?.writeText(d.copy_url)); toast.success("Deck link copied") }}><Copy /></IconAction>
        {d.source === "custom" && <IconAction label="Delete this deck" onClick={async () => { await run("deck_delete", d.id); reload() }}><Trash2 /></IconAction>}
        <Button size="sm" onClick={async () => {
          const result = app ? await run("use_deck", d.id) : null
          if (app && (!result || result.error)) return
          if (app) localStorage.removeItem(ACTIVE)
          else localStorage.setItem(ACTIVE, JSON.stringify({ name: d.name, cards: d.cards, playable: false }))
          refresh()
          go("play")
        }}><PlayIcon />{t("Use", "استخدم")}</Button>
        {!playable && (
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
  const { t } = usePlayLanguage()
  const [link, setLink] = useState("")
  const [name, setName] = useState("")
  const [err, setErr] = useState("")
  const valid = useMemo(() => link.trim().length > 10, [link])
  const save = async () => {
    setErr("")
    try {
      const r = await call<{ error?: string }>("deck_import", link, name)
      if (r.error) { setErr(r.error); return }
      toast.success(t("Deck saved in My decks", "الديك اتحفظ في ديكاتي"))
      onOpenChange(false); setLink(""); setName(""); onSaved()
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("Import a deck", "استورد ديك")}</DialogTitle>
          <DialogDescription>{t("Paste a Clash Royale deck link or 8 card IDs.", "الصق رابط ديك من اللعبة أو أرقام ٨ كروت.")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <Input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://link.clashroyale.com/…" aria-label="Deck link" aria-invalid={Boolean(err)} />
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name (optional)" aria-label="Deck name" />
          {err && <p className="text-[12.5px] text-destructive" role="alert">{err}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t("Cancel", "إلغاء")}</Button>
          <Button disabled={!valid} onClick={save}>{t("Save deck", "احفظ الديك")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
