import { useState } from "react"
import { toast } from "sonner"
import { Eye, OctagonX, Play as PlayIcon, Square, MonitorSmartphone, ExternalLink, Layers } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Panel, PageHeader, Section, DeckStrip, Pill, Dot, ErrorState, Loading, Empty } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { DeckCheck, DeckPicture } from "@/lib/types"
import type { PageKey } from "@/lib/nav"

type Pics = { pictures: DeckPicture[]; check: DeckCheck; average_elixir: number | null; cycle: number | null }

async function act(name: string, ...args: unknown[]) {
  try {
    const r = await call<{ error?: string } | unknown>(name, ...args)
    const err = (r as { error?: string })?.error
    if (err) toast.error(err)
    return r
  } catch (e) {
    toast.error((e as Error).message)
  }
}

export default function Play({ go }: { go: (p: PageKey) => void }) {
  const { state, app, refresh } = useApp()
  if (!app) return (
    <div className="space-y-6">
      <PageHeader title="Play" description="Choose a model and a deck, check the emulator, then start." />
      <Empty icon={<PlayIcon />} title="Play runs inside Clash Farmer Ultimate">This preview has the real library and data, but no model or device. Start the app to play.</Empty>
    </div>
  )
  if (!state) return <Loading rows={5} />
  const deck = state.decks.find((d) => d.index === state.deck_index)
  const busy = state.running || state.analyzing
  const set = async (name: string, v: number) => { await act(name, v); refresh() }

  return (
    <div className="space-y-6">
      <PageHeader title="Play" description="Choose a model and a deck, check the emulator, then start. Nothing starts by itself; F9 stops everything, anywhere in Windows."
        actions={<Button variant="outline" onClick={() => act("open_workbench", "play")}><ExternalLink /> Classic controls</Button>} />

      <Panel className="gap-0 p-0">
        <div className="grid gap-5 p-5 md:grid-cols-2 xl:grid-cols-[1.2fr_1.2fr_0.8fr_0.6fr]">
          <Field label="AI model">
            <Select value={String(state.model_index)} onValueChange={(v) => set("set_model", Number(v))} disabled={busy}>
              <SelectTrigger className="h-10 w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{state.models.map((m) => <SelectItem key={m.index} value={String(m.index)}>{m.name}</SelectItem>)}</SelectContent>
            </Select>
          </Field>
          <Field label="Deck">
            <Select value={String(state.deck_index)} onValueChange={(v) => set("set_deck", Number(v))} disabled={busy || state.decks.length === 0}>
              <SelectTrigger className="h-10 w-full"><SelectValue placeholder="No deck for this model" /></SelectTrigger>
              <SelectContent>{state.decks.map((d) => <SelectItem key={d.index} value={String(d.index)}>{d.name}</SelectItem>)}</SelectContent>
            </Select>
          </Field>
          <Field label="Mode">
            <Select value={String(state.mode_index)} onValueChange={(v) => set("set_mode", Number(v))} disabled={busy}>
              <SelectTrigger className="h-10 w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{state.modes.map((m) => <SelectItem key={m.index} value={String(m.index)}>{m.name}</SelectItem>)}</SelectContent>
            </Select>
          </Field>
          <Field label="Matches">
            <Input type="number" min={1} max={50} value={state.matches} disabled={busy} className="h-10 tabular"
              onChange={(e) => { const n = Math.max(1, Math.min(50, Number(e.target.value) || 1)); set("set_matches", n) }} />
          </Field>
        </div>
        <div className="flex flex-wrap items-center gap-3 border-t px-5 py-4">
          <div className="flex min-w-0 flex-1 items-center gap-2 text-[13px]">
            <Dot tone={state.running ? "good" : state.analyzing ? "info" : state.can_start ? "good" : "warn"} pulse={busy} />
            <span className="truncate">{state.running ? "Playing" : state.analyzing ? "Watching: the model reads the screen, no taps" : state.can_start ? "Ready" : (state.start_reason || state.model_problem || "Not ready")}</span>
          </div>
          {busy ? (
            <Button variant="outline" size="lg" className="h-10" onClick={() => act("stop")}><Square /> Stop</Button>
          ) : (
            <>
              <Button variant="outline" size="lg" className="h-10" disabled={!state.can_watch} onClick={() => act("watch")} title="The model reads the screen and shows its decisions; no taps">
                <Eye /> Watch only
              </Button>
              <Button size="lg" className="h-10 min-w-32" disabled={!state.can_start} onClick={() => act("start_play")}><PlayIcon className="fill-current" /> Start</Button>
            </>
          )}
          <Button variant="destructive" size="lg" className="h-10" onClick={() => act("emergency_stop")} title="Stops play, the match loop and the analysis (F9 works anywhere in Windows)">
            <OctagonX /> Stop all <kbd className="ml-1 rounded bg-white/20 px-1 text-[10.5px]">F9</kbd>
          </Button>
        </div>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-[1.7fr_1fr]">
        <Section title={deck?.name ?? "Deck"} description="Set the same deck in the game before Start: Start checks it against the screen."
          actions={<Button variant="ghost" size="sm" onClick={() => go("decks")}><Layers /> Deck library</Button>}>
          {deck ? <DeckView cards={deck.cards} /> : <Empty title="No deck for this model">Pick a deck this model plays, or train a model for your deck in the Training Lab.</Empty>}
        </Section>
        <Section title="Checks">
          <Panel className="space-y-3">
            <Check ok={!state.model_problem} label="Model" value={state.model_problem || state.model || "–"} />
            <Check ok={Boolean(state.device)} label="Emulator" value={state.device ? `${state.device.emulator} #${state.device.index}` : "not chosen"}
              action={<Button variant="outline" size="sm" onClick={async () => { await act("pick_device"); refresh() }}><MonitorSmartphone /> Choose</Button>} />
            <Check ok={state.server_online} label="Bot service" value={state.server_online ? "online" : "offline"} />
            <Check ok={state.fps != null && state.fps > 0} neutral={!busy} label="Model speed" value={state.fps ? `${state.fps.toFixed(1)} answers/s` : "starts with Watch or Start"} />
          </Panel>
        </Section>
      </div>

      {busy && (
        <Section title="Now">
          <Panel>
            <div className="text-[13px]">{state.decision || "Waiting for the first decision…"}</div>
            <div className="mt-1 text-[12px] text-muted-foreground">{state.status}</div>
            <div className="mt-3"><Button variant="outline" size="sm" onClick={() => go("live")}>Open Live</Button></div>
          </Panel>
        </Section>
      )}
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="space-y-1.5"><Label className="text-[12px] font-medium text-muted-foreground">{label}</Label>{children}</div>
}

function Check({ ok, neutral, label, value, action }: { ok: boolean; neutral?: boolean; label: string; value: string; action?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      <Dot tone={neutral ? "idle" : ok ? "good" : "warn"} />
      <div className="min-w-0 flex-1">
        <div className="text-[12px] text-muted-foreground">{label}</div>
        <div className="truncate text-[13px]" title={value}>{value}</div>
      </div>
      {!ok && action}
    </div>
  )
}

function DeckView({ cards }: { cards: string[] }) {
  const { data, error, loading } = useCall<Pics>("deck_pictures", cards)
  const [expanded] = useState(false)
  if (error) return <ErrorState error={error} />
  if (loading || !data) return <Loading rows={2} />
  return (
    <Panel className="gap-4">
      <DeckStrip pictures={data.pictures} size={expanded ? 88 : 76} />
      <div className="flex flex-wrap items-center gap-2">
        {data.average_elixir != null && <Pill>{data.average_elixir} avg elixir</Pill>}
        {data.cycle != null && <Pill>{data.cycle} cycle</Pill>}
        {data.check.evo > 0 && <Pill>{data.check.evo} evolution{data.check.evo > 1 ? "s" : ""}</Pill>}
        {data.check.hero > 0 && <Pill>{data.check.hero} hero{data.check.hero > 1 ? "es" : ""}</Pill>}
        {data.check.problems.map((p) => <Pill key={p} tone="bad">{p}</Pill>)}
        {data.check.notes.map((p) => <Pill key={p} tone="warn">{p}</Pill>)}
      </div>
    </Panel>
  )
}
