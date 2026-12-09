// Setup & settings: eight checks, in the order a player fixes them, on every emulator copy of this PC (read-only),
// then the app's settings and the device details as tabs of the same page.
import { lazy, Suspense, useEffect, useMemo, useState } from "react"
import { AnimatePresence, motion } from "motion/react"
import { toast } from "sonner"
import {
  ArrowRight, Check, Gamepad2, Layers, Loader2, Lock, MonitorSmartphone, Play, RectangleVertical, RefreshCw, ScanEye, Smartphone,
  Sparkles, TabletSmartphone, Wand2, X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { EmulatorChoices, type EmulatorCopy } from "@/components/cf/emulator-choices"
import { SessionStatus } from "@/components/cf/session-status"
import { DeckStrip, Loading, Panel, Seg } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { call, inApp } from "@/lib/bridge"
import { ACTIVE, CONFIRM, deckReceipt, readDeckValue, type SelectedDeck } from "@/lib/deck-workspace"
import { useCall } from "@/lib/use-call"
import type { DeckPicture } from "@/lib/types"
import type { PageProps } from "@/lib/nav"

const Settings = lazy(() => import("@/pages/settings"))
const Device = lazy(() => import("@/pages/device"))

type State = "pass" | "todo" | "wait" | "fail" | "idle" | "busy"
type Step = { key: string; title: string; state: State; summary: string; detail?: string; version?: string | null }
type Answer = { steps: Step[]; devices: EmulatorCopy[]; installed: { emulator: string; name: string; copies: number; error?: string }[]
  chosen: { emulator: string; index: number | string; name: string; title: string } | null; checked_at: string
  preview?: { source: string; size: [number, number]; url: string } | null }

const ICON: Record<string, typeof Check> = {
  emulator: MonitorSmartphone, device: TabletSmartphone, android: Smartphone, display: RectangleVertical, game: Gamepad2,
  observer: ScanEye, deck: Layers, ready: Sparkles,
}
const PLAN: [string, string, string][] = [
  ["emulator", "Emulator", "Not checked yet."], ["device", "Emulator for play", "Not checked yet."],
  ["android", "Android", "Not checked yet."], ["display", "Screen", "Not checked yet."],
  ["game", "Clash Royale", "Not checked yet."], ["observer", "Observer helpers", "Not checked yet."],
  ["deck", "Your deck", "Not checked yet."], ["ready", "Readiness", "Not checked yet."],
]
const WORD: Record<State, string> = { pass: "Passed", todo: "Your turn", wait: "Waiting", fail: "Fix this", idle: "To do", busy: "Checking" }
let kept: Answer | null = null
let keptTab = "setup"

export default function Setup({ go }: PageProps) {
  const [tab, setTab] = useState(keptTab)
  const pick = (t: string) => { keptTab = t; setTab(t) }
  return (
    <div className="space-y-5">
      <SessionStatus />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[22px] font-semibold tracking-[-0.01em]">Setup & settings</h1>
          <p className="mt-1 text-[13.5px] text-muted-foreground">Everything Crownlab needs before it plays, checked on every emulator on this PC.</p>
        </div>
        <Seg label="Setup and settings" value={tab} set={pick} items={[{ k: "setup", n: "Setup" }, { k: "settings", n: "Settings" }, { k: "device", n: "Devices" }]} />
      </div>
      <Suspense fallback={<Loading rows={5} />}>
        {tab === "setup" && <Checks go={go} />}
        {tab === "settings" && <Settings />}
        {tab === "device" && <Device />}
      </Suspense>
    </div>
  )
}

function Checks({ go }: PageProps) {
  const { app, state, refresh } = useApp()
  const [answer, setAnswer] = useState<Answer | null>(kept)
  const [busy, setBusy] = useState(false)
  const [previewError, setPreviewError] = useState(false)
  const [previewAccount, setPreviewAccount] = useState<string | null>(null)
  const [shown, setShown] = useState(kept ? 8 : 0)
  const [open, setOpen] = useState<string | null>(null)
  const [legacyActive] = useState(() => readDeckValue<SelectedDeck>(ACTIVE))
  const active = state?.active_deck ?? legacyActive
  const backend = state?.decks.find((d) => d.index === state.deck_index)
  const deck = active ?? (backend ? { name: backend.name, cards: backend.cards, playable: true } : null)
  const confirmed = Boolean(state?.device && deck?.cards.length === 8 &&
    localStorage.getItem(CONFIRM) === deckReceipt(state.account, state.device, deck.cards))
  const preview = previewAccount === state?.account && answer?.chosen &&
    answer.chosen.emulator === state?.device?.emulator &&
    String(answer.chosen.index) === String(state?.device?.index) ? answer.preview : null
  const pictures = useCall<{ pictures: DeckPicture[] }>("deck_pictures", deck?.cards ?? [])

  const check = async (preview = false) => {
    setBusy(true); setShown(0); setPreviewError(false)
    try {
      const result = await call<Answer>("setup_check", state?.account ?? "", ...(preview ? [true] : []))
      kept = { ...result, preview: null }; setAnswer(result)
      setPreviewAccount(preview ? state?.account ?? null : null)
      setPreviewError(preview && !result.preview)
      refresh()
    } catch (e) { toast.error("Check failed", { description: (e as Error).message }) }
    finally { setBusy(false) }
  }
  useEffect(() => { if (!kept && inApp() && state?.account) void check() }, [state?.account])           // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {                                                     // the results arrive one after the other
    if (!answer || shown >= 8) return
    const id = window.setTimeout(() => setShown((n) => n + 1), 70)
    return () => window.clearTimeout(id)
  }, [answer, shown])

  const steps = useMemo<Step[]>(() => {
    const base = PLAN.map(([key, title, summary]) => answer?.steps.find((s) => s.key === key)
      ?? { key, title, state: "idle" as State, summary })
    const deckOk = Boolean(deck && deck.cards.length === 8)
    base[6] = { key: "deck", title: "Your deck", state: deckOk && deck?.playable && confirmed ? "pass" : "todo",
      summary: !deckOk ? "No deck chosen yet." : !deck?.playable ? "Choose a model that supports this deck."
        : confirmed ? `Deck confirmed: ${deck.name}.` : `Confirm ${deck.name} in Play.`,
      detail: deckOk ? "Before the first battle, set the same deck in Clash Royale and confirm it in Play." : "Pick a deck in Decks and press Save and use." }
    const before = base.slice(0, 7).every((s) => s.state === "pass")
    const model = app ? Boolean(state?.model && !state.model_problem) : false
    base[7] = { key: "ready", title: "Readiness", state: !answer ? "idle" : before && model ? "pass" : model ? "wait" : "todo",
      summary: !answer ? "Not checked yet." : before && model ? "Everything is ready to play." : !model
        ? (state?.model_problem ? `AI model: ${state.model_problem}` : "No AI model is ready.") : "Waiting for the checks above.",
      detail: "Every check must pass before Crownlab starts a battle." }
    return base.map((s, i) => busy ? { ...s, state: "busy" as State } : i < shown || i >= 6 ? s : { ...s, state: "idle" as State })
  }, [answer, busy, shown, deck?.name, deck?.cards.length, deck?.playable, confirmed, app, state?.model, state?.model_problem])
  const passed = steps.filter((s) => s.state === "pass").length
  const first = steps.find((s) => s.state !== "pass")?.key ?? "ready"
  const current = steps.find((s) => s.key === (open ?? first)) ?? steps[0]
  const index = steps.indexOf(current)

  return (
    <div className="space-y-5">
      <Panel className="crown-setup-hero flex-row flex-wrap items-center gap-4">
        <Button size="lg" onClick={() => void check()} disabled={busy} className="crown-cta">
          {busy ? <Loader2 className="animate-spin" /> : <Wand2 />}{busy ? "Checking" : answer ? "Check again" : "Check everything"}
        </Button>
        <p className="min-w-0 flex-1 text-[13.5px] text-muted-foreground">
          Checks LDPlayer, MuMu Player and BlueStacks, the copy chosen for play, the game and the AI. It only reads: nothing on the emulator or in the game is changed.
        </p>
        {answer && <span className="text-[12px] text-muted-foreground tabular">Checked {answer.checked_at}</span>}
      </Panel>

      <div className="flex items-center gap-3" aria-live="polite">
        <div className="crown-progress" role="progressbar" aria-valuemin={0} aria-valuemax={8} aria-valuenow={passed} aria-label="Checks passed">
          <motion.span initial={false} animate={{ width: `${(passed / 8) * 100}%` }} transition={{ type: "spring", stiffness: 160, damping: 26 }} />
        </div>
        <span className="shrink-0 text-[13px] text-muted-foreground tabular">{passed} of 8 checks passed</span>
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(250px,320px)_1fr]">
        <ol className="crown-steps grid grid-cols-2 gap-1.5 sm:grid-cols-3 lg:grid-cols-1" aria-label="Setup checks">
          {steps.map((s, i) => {
            const Icon = ICON[s.key] ?? Check
            return <li key={s.key}>
              <button type="button" className="crown-step" data-state={s.state} aria-current={s.key === current.key ? "step" : undefined}
                onClick={() => setOpen(s.key)}>
                <span className="crown-step-mark" aria-hidden>
                  <AnimatePresence mode="wait" initial={false}>
                    {s.state === "pass" ? <motion.span key="ok" initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.4, opacity: 0 }}
                      transition={{ type: "spring", stiffness: 600, damping: 26 }}><Check className="size-3.5" strokeWidth={3} /></motion.span>
                      : s.state === "busy" ? <motion.span key="busy" initial={{ opacity: 0 }} animate={{ opacity: 1 }}><Loader2 className="size-3.5 animate-spin" /></motion.span>
                      : s.state === "fail" ? <motion.span key="bad" initial={{ scale: 0.4 }} animate={{ scale: 1 }}><X className="size-3.5" strokeWidth={3} /></motion.span>
                      : <motion.span key="n" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>{i + 1}</motion.span>}
                  </AnimatePresence>
                </span>
                <span className="min-w-0 text-left">
                  <span className="flex items-center gap-1.5 text-[13.5px] font-medium"><Icon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />{s.title}</span>
                  <span className="line-clamp-2 text-[12.5px] text-muted-foreground">{s.state === "busy" ? "Checking…" : s.summary}</span>
                </span>
              </button>
            </li>
          })}
        </ol>

        <AnimatePresence mode="wait" initial={false}>
          <motion.section key={current.key} initial={{ opacity: 0, x: 6 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -6 }}
            transition={{ duration: 0.13, ease: [0.22, 1, 0.36, 1] }} className="crown-step-panel" aria-label={current.title}>
            <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
              <span className="text-muted-foreground tabular">Step {index + 1} of 8</span>
              <span className="crown-state" data-state={current.state}>{WORD[current.state]}</span>
            </div>
            <h2 className="mt-3 text-[22px] font-semibold tracking-[-0.01em]">{current.title}</h2>
            <p className="mt-2 max-w-[68ch] text-[14.5px] leading-relaxed">{current.state === "busy" ? "Checking…" : current.summary}</p>
            {current.detail && <p className="mt-1.5 max-w-[68ch] text-[13.5px] leading-relaxed text-muted-foreground">{current.detail}</p>}

            {current.key === "emulator" && answer && <ul className="mt-4 flex flex-wrap gap-2">
              {answer.installed.map((i) => <li key={i.emulator} className="crown-chip" data-tone={i.copies ? "good" : "idle"}>
                {i.name} · {i.copies} {i.copies === 1 ? "copy" : "copies"}</li>)}
              {!answer.installed.length && <li className="text-[13px] text-muted-foreground">None found.</li>}
            </ul>}

            {current.key === "device" && <div className="mt-4">
              <EmulatorChoices copies={answer?.devices ?? []} busy={busy} onSelected={() => void check()} />
            </div>}
            {current.key === "game" && current.version && <p className="mt-3 text-[13px] text-muted-foreground">Installed version <b className="text-foreground tabular">{current.version}</b></p>}

            {current.key === "observer" && !busy && preview && <figure className="mt-4 space-y-2">
              <img src={preview.url} alt="Clash Royale on the selected emulator" className="max-h-96 max-w-full rounded-lg border object-contain" />
              <figcaption className="text-sm text-muted-foreground">{preview.source} · {preview.size.join(" × ")} · {answer?.checked_at}</figcaption>
            </figure>}
            {current.key === "observer" && previewError && <p role="status" className="mt-3 text-sm text-muted-foreground">
              Open Clash Royale in the foreground on the selected emulator, then capture again.
            </p>}
            {current.key === "deck" && deck && pictures.data && <div className="mt-4 max-w-[560px]"><DeckStrip pictures={pictures.data.pictures} size={64} /></div>}

            <div className="mt-6 flex flex-wrap items-center gap-2">
              {current.key === "observer" && app && <Button disabled={busy || !answer?.chosen} onClick={() => void check(true)}><ScanEye />Capture preview</Button>}
              {current.key === "device" && <Button variant="outline" onClick={() => go("device")}>Device details</Button>}
              {current.key === "deck" && <Button variant={current.state === "pass" ? "outline" : "default"} onClick={() => go("decks")}><Layers />{deck ? "Change deck" : "Choose a deck"}</Button>}
              {current.key === "deck" && deck?.playable && !confirmed && <Button onClick={() => go("play")}><Check />Confirm in Play</Button>}
              {current.key === "ready" && current.state === "pass" && <Button onClick={() => go("play")}><Play />Go to Play</Button>}
              {current.key !== "deck" && <Button variant="outline" disabled={busy} onClick={() => void check()}><RefreshCw />{answer ? "Check again" : "Check now"}</Button>}
              {index < 7 && <Button variant="ghost" onClick={() => setOpen(steps[index + 1].key)}>Next: {steps[index + 1].title}<ArrowRight /></Button>}
            </div>
          </motion.section>
        </AnimatePresence>
      </div>

      <Panel className="crown-note flex-row items-start gap-3">
        <Lock className="mt-0.5 size-5 shrink-0 text-primary" aria-hidden />
        <div className="text-[13.5px]"><div className="font-medium">Crownlab never asks for your passwords</div>
          <div className="text-muted-foreground">Sign in to Google and Clash Royale yourself, inside the emulator. Crownlab reads the screen and taps through ADB: no game memory, nothing injected.</div></div>
      </Panel>
    </div>
  )
}

