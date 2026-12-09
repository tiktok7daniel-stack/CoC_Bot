import { useEffect, useState } from "react"
import { ExternalLink, Keyboard, Moon, ShieldCheck, Sun, Image as ImageIcon, Wrench } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Section, Pill, ErrorState, Loading } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import { Versions } from "@/components/cf/versions"

type Assets = { manifest: { source: string; source_commit: string; licence: string; count: number; built: string; missing_forms: unknown[]; cards_without_picture: unknown[] }; verify: { pictures: number; bad: string[] } }
const KEYS: [string, string][] = [["F9", "Stop everything, anywhere in Windows"], ["Ctrl K", "Go to any page"], ["Ctrl 1 … 9", "Open a page in the sidebar's order"], ["Ctrl T", "Light / dark"], ["F11", "Full screen (Escape leaves it)"]]

function PowerSettings() {
  const { data, error, loading, reload } = useCall<{ name: string | null; active: boolean; ready: boolean; installing: boolean }>("gpu_status")
  return <Section title="Speed & power">
    {error ? <ErrorState error={error} retry={reload} /> : loading ? <Loading rows={2} /> : <Panel className="flex-row flex-wrap items-center justify-between gap-3">
      <div><p className="font-medium">Graphics acceleration</p><p className="text-sm text-muted-foreground">{data?.name ?? "No NVIDIA GPU detected"}</p></div>
      <Pill tone={data?.active ? "good" : "idle"}>{data?.installing ? "Installing" : data?.active ? "Active" : data?.ready ? "Ready after restart" : "Inactive"}</Pill>
    </Panel>}
  </Section>
}

export default function Settings() {
  const { app, state, refresh } = useApp()
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"))
  const [textSize, setTextSizeState] = useState(() => localStorage.getItem("cf-text-size") === "large" ? "large" : "default")
  const [deckLayout, setDeckLayoutState] = useState(() => localStorage.getItem("cf-deck-layout") === "1" ? "1" : "2")
  const [switchMode, setSwitchModeState] = useState(() => localStorage.getItem("cf-switch-mode-deck") === "1")
  const [autoReplay, setAutoReplayState] = useState(() => localStorage.getItem("cf-auto-replay") === "1")
  const [rememberLimits, setRememberLimitsState] = useState(() => localStorage.getItem("cf-remember-limits") === "1")
  const setTextSize = (s: string) => { localStorage.setItem("cf-text-size", s); setTextSizeState(s); document.documentElement.classList.toggle("large-text", s === "large") }
  const setDeckLayout = (s: string) => { localStorage.setItem("cf-deck-layout", s); document.documentElement.dataset.deckLayout = s; setDeckLayoutState(s) }
  const setSwitchMode = (v: boolean) => { localStorage.setItem("cf-switch-mode-deck", v ? "1" : "0"); setSwitchModeState(v) }
  const setAutoReplay = (v: boolean) => { localStorage.setItem("cf-auto-replay", v ? "1" : "0"); setAutoReplayState(v) }
  const setRememberLimits = (v: boolean) => { localStorage.setItem("cf-remember-limits", v ? "1" : "0"); setRememberLimitsState(v) }
  useEffect(() => { const o = new MutationObserver(() => setDark(document.documentElement.classList.contains("dark"))); o.observe(document.documentElement, { attributes: true }); return () => o.disconnect() }, [])
  const theme = (d: boolean) => { document.documentElement.classList.toggle("dark", d); localStorage.setItem("cf-theme", d ? "dark" : "light"); window.dispatchEvent(new Event("cf-theme-changed")); call("set_theme", d ? "dark" : "light").catch(() => {}) }
  const assets = useCall<Assets>("assets")
  return (
    <div className="max-w-5xl space-y-8">
      <PageHeader title="Settings" description="Appearance, shortcuts, the full classic tools and where every picture comes from." />
      <Section title="Appearance">
        <Panel className="flex-row items-center justify-between">
          <label htmlFor="play-language">Play &amp; Decks language / اللغة</label>
          <select id="play-language" className="rounded border bg-background p-2" value={state?.language ?? "en"} disabled={!app}
            onChange={(event) => { void call("set_language", event.target.value).then(refresh) }}>
            <option value="ar">العربية</option><option value="en">English</option>
          </select>
        </Panel>
        <Panel className="flex-row items-center gap-4">
          <div className="flex-1"><div className="text-[13.5px] font-medium">Theme</div><div className="text-[12.5px] text-muted-foreground">Kept for the next start. Animations follow Windows' "reduce motion" setting.</div></div>
          <div className="inline-flex rounded-lg bg-muted p-[3px]" role="radiogroup" aria-label="Theme">
            <button type="button" role="radio" aria-checked={!dark} onClick={() => theme(false)} className={`inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] ${!dark ? "bg-card shadow-sm" : "text-muted-foreground"}`}><Sun className="size-4" /> Light</button>
            <button type="button" role="radio" aria-checked={dark} onClick={() => theme(true)} className={`inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] ${dark ? "bg-card shadow-sm" : "text-muted-foreground"}`}><Moon className="size-4" /> Dark</button>
          </div>
        </Panel>
        <Panel className="flex-row items-center gap-4">
          <div className="flex-1"><div className="text-[13.5px] font-medium">Text size</div></div>
          <div className="inline-flex rounded-lg bg-muted p-[3px]" role="radiogroup" aria-label="Text size">
            <button type="button" role="radio" aria-checked={textSize === "default"} onClick={() => setTextSize("default")} className={`inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] ${textSize === "default" ? "bg-card shadow-sm" : "text-muted-foreground"}`}>Default</button>
            <button type="button" role="radio" aria-checked={textSize === "large"} onClick={() => setTextSize("large")} className={`inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] ${textSize === "large" ? "bg-card shadow-sm" : "text-muted-foreground"}`}>Large</button>
          </div>
        </Panel>
        <Panel className="flex-row items-center gap-4">
          <div className="flex-1"><div className="text-[13.5px] font-medium">Deck layout</div><div className="text-[12.5px] text-muted-foreground">How cards are laid out in deck lists.</div></div>
          <div className="inline-flex rounded-lg bg-muted p-[3px]" role="radiogroup" aria-label="Deck layout">
            <button type="button" role="radio" aria-checked={deckLayout === "1"} onClick={() => setDeckLayout("1")} className={`inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] ${deckLayout === "1" ? "bg-card shadow-sm" : "text-muted-foreground"}`}>1 row</button>
            <button type="button" role="radio" aria-checked={deckLayout === "2"} onClick={() => setDeckLayout("2")} className={`inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-[13px] ${deckLayout === "2" ? "bg-card shadow-sm" : "text-muted-foreground"}`}>2 rows</button>
          </div>
        </Panel>
      </Section>
      {app && <PowerSettings />}
      <Section title="Component versions" description="Statuses: Available, Compatible, Verified, Unsupported, Update required, Not tested.">
        <Versions />
      </Section>
      <Section title="Playing" description="Automation and session behaviour.">
        <Panel className="gap-0 divide-y divide-border">
          <div className="flex items-center justify-between p-4">
            <div><div className="text-[13.5px] font-medium">Switch mode to match the deck</div><div className="text-[12.5px] text-muted-foreground">Picking a deck from a mode&#39;s best decks also selects that mode on Play.</div></div>
            <button type="button" role="switch" aria-checked={switchMode} onClick={() => setSwitchMode(!switchMode)}
              className={`relative ml-4 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${switchMode ? "bg-primary" : "bg-muted"}`}>
              <span className={`block h-5 w-5 rounded-full bg-background shadow transition-transform ${switchMode ? "translate-x-5" : "translate-x-0.5"}`} />
            </button>
          </div>
          <div className="flex items-center justify-between p-4">
            <div><div className="text-[13.5px] font-medium">Auto-replay challenge</div><div className="text-[12.5px] text-muted-foreground">Re-enter completed challenge runs automatically. Applies to new sessions.</div></div>
            <button type="button" role="switch" aria-checked={autoReplay} onClick={() => setAutoReplay(!autoReplay)}
              className={`relative ml-4 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${autoReplay ? "bg-primary" : "bg-muted"}`}>
              <span className={`block h-5 w-5 rounded-full bg-background shadow transition-transform ${autoReplay ? "translate-x-5" : "translate-x-0.5"}`} />
            </button>
          </div>
          <div className="flex items-center justify-between p-4">
            <div><div className="text-[13.5px] font-medium">Remember my last limits</div><div className="text-[12.5px] text-muted-foreground">Restore session limits from the previous automatic session.</div></div>
            <button type="button" role="switch" aria-checked={rememberLimits} onClick={() => setRememberLimits(!rememberLimits)}
              className={`relative ml-4 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${rememberLimits ? "bg-primary" : "bg-muted"}`}>
              <span className={`block h-5 w-5 rounded-full bg-background shadow transition-transform ${rememberLimits ? "translate-x-5" : "translate-x-0.5"}`} />
            </button>
          </div>
        </Panel>
      </Section>
      <Section title="Keyboard">
        <Panel className="gap-2.5">
          {KEYS.map(([k, v]) => <div key={k} className="flex items-center gap-3 text-[13px]"><Keyboard className="size-4 text-muted-foreground" /><kbd className="min-w-24 rounded border bg-muted px-2 py-0.5 text-center text-[12px] font-medium">{k}</kbd><span className="text-muted-foreground">{v}</span></div>)}
        </Panel>
      </Section>
      <Section title="Advanced tools" description="The complete engineering screens: every option of the bot, logs and diagnostics.">
        <Panel className="flex-row flex-wrap gap-2">
          <Button variant="outline" disabled={!app} onClick={() => call("open_workbench", "settings")}><Wrench /> Bot settings & diagnostics</Button>
          <Button variant="outline" disabled={!app} onClick={() => call("open_workbench", "live")}><ExternalLink /> Live view</Button>
        </Panel>
      </Section>
      <Section title="Card pictures" description="Shown in the interface only. The pictures vision and training use are separate and unchanged.">
        {assets.error ? <ErrorState error={assets.error} /> : assets.loading || !assets.data ? <Loading rows={2} /> : (
          <Panel className="gap-3 text-[13px]">
            <div className="flex flex-wrap items-center gap-2">
              <Pill tone={assets.data.verify.bad.length ? "bad" : "good"}><ImageIcon className="size-3.5" />{assets.data.verify.pictures - assets.data.verify.bad.length} / {assets.data.verify.pictures} pictures match their checksum</Pill>
              <Pill>{assets.data.manifest.missing_forms.length} forms without their own picture</Pill>
              <Pill>built {assets.data.manifest.built}</Pill>
            </div>
            <p className="text-muted-foreground">{assets.data.manifest.licence}</p>
            <p className="font-mono text-[11.5px] text-muted-foreground">{assets.data.manifest.source} @ {assets.data.manifest.source_commit.slice(0, 10)}</p>
          </Panel>
        )}
      </Section>
      <Section title="Privacy and fair play">
        <Panel className="flex-row items-start gap-3">
          <ShieldCheck className="mt-0.5 size-5 shrink-0 text-primary" />
          <div className="text-[13px] text-muted-foreground">Crownlab supports local screen observation and an optional read-only memory observation backend. Screen-based model input remains screen-derived. Remote access requires explicit configuration and valid activation. Crownlab is not affiliated with, endorsed by or representative of Supercell.</div>
        </Panel>
      </Section>
    </div>
  )
}
