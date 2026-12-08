// Clash Farmer product components on top of shadcn/ui. Every data view has a loading, an empty and an error state.
import { type ReactNode, useState } from "react"
import { useReducedMotion } from "motion/react"
import { AlertTriangle, Camera, CircleCheck, CircleDashed, CircleX, Droplet, ImageOff, RefreshCw, Sparkles, Crown } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { NumberTicker } from "@/components/ui/number-ticker"
import { DotPattern } from "@/components/ui/dot-pattern"
import { cn } from "@/lib/utils"
import { fileUrl } from "@/lib/bridge"
import type { Art, Variant } from "@/lib/types"

// ----------------------------------------------------------------------------------------------- brand
/** The Clash Farmer crest: a shield with a sprout under a crown notch (original mark). */
export function Crest({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8", className)} aria-hidden="true">
      <path d="M16 2.5 27 6.6v8.6c0 7-4.6 12.2-11 14.3C9.6 27.4 5 22.2 5 15.2V6.6L16 2.5Z" fill="var(--primary)" />
      <path d="M16 2.5 27 6.6v8.6c0 7-4.6 12.2-11 14.3V2.5Z" fill="black" opacity=".12" />
      <path d="m10.5 9.2 2.4 2 3.1-3.4 3.1 3.4 2.4-2-.9 4.6h-9.2l-.9-4.6Z" fill="var(--gold)" />
      <path d="M16 24.5v-6.8m0 0c0-2.6-2-4.2-4.6-4.2.1 2.6 2 4.2 4.6 4.2Zm0 0c0-2.4 1.9-3.9 4.4-3.9-.1 2.4-1.9 3.9-4.4 3.9Z"
        stroke="var(--primary-foreground)" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" fill="none" />
    </svg>
  )
}

// ----------------------------------------------------------------------------------------------- page frame
export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 pb-5">
      <div className="min-w-0">
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] text-foreground">{title}</h1>
        {description && <p className="mt-1 max-w-[70ch] text-[13.5px] text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function Section({ title, description, actions, children, className }: { title: string; description?: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("space-y-3", className)}>
      <div className="flex items-end justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
          {description && <p className="text-[12.5px] text-muted-foreground">{description}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}

export function Panel({ className, children }: { className?: string; children: ReactNode }) {
  return <Card className={cn("gap-0 p-5 shadow-none ring-1 ring-border", className)}>{children}</Card>
}

// ----------------------------------------------------------------------------------------------- numbers
export function AnimatedNumber({ value, decimals = 0, className }: { value: number; decimals?: number; className?: string }) {
  const reduce = useReducedMotion()
  if (reduce || !Number.isFinite(value)) return <span className={cn("tabular", className)}>{Number.isFinite(value) ? value.toFixed(decimals) : "–"}</span>
  return <NumberTicker value={value} decimalPlaces={decimals} className={cn("tabular text-inherit dark:text-inherit", className)} />
}

export function Stat({ label, value, decimals, suffix, hint, tone }: { label: string; value: number | null | undefined; decimals?: number; suffix?: string; hint?: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <Panel className="p-4">
      <div className="text-[12px] font-medium text-muted-foreground">{label}</div>
      <div className={cn("mt-1 text-[26px] font-semibold leading-tight tracking-tight",
        tone === "good" && "text-success", tone === "warn" && "text-warning", tone === "bad" && "text-destructive")}>
        {value == null ? <span className="text-muted-foreground">–</span> : <><AnimatedNumber value={value} decimals={decimals} />{suffix && <span className="ml-0.5 text-[15px] font-medium text-muted-foreground">{suffix}</span>}</>}
      </div>
      {hint && <div className="mt-0.5 truncate text-[12px] text-muted-foreground" title={hint}>{hint}</div>}
    </Panel>
  )
}

// ----------------------------------------------------------------------------------------------- states
export function Loading({ rows = 3, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("space-y-2", className)} role="status" aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading</span>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-10 w-full" />)}
    </div>
  )
}

export function ErrorState({ error, retry }: { error: Error; retry?: () => void }) {
  const needsApp = (error as { needsApp?: boolean }).needsApp
  return (
    <Panel className="flex-row items-start gap-3 border-destructive/30">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="text-[13.5px] font-medium">{needsApp ? "Available in the app" : "This could not be read"}</div>
        <div className="mt-0.5 break-words text-[12.5px] text-muted-foreground">{needsApp ? "This part talks to the running app (model, device). Open Clash Farmer Ultimate to use it." : error.message}</div>
      </div>
      {retry && !needsApp && <Button variant="outline" size="sm" onClick={retry}><RefreshCw /> Retry</Button>}
    </Panel>
  )
}

export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-dashed px-6 py-12 text-center">
      <DotPattern className="text-muted-foreground/20 [mask-image:radial-gradient(260px_circle_at_center,white,transparent)]" />
      <div className="relative mx-auto flex max-w-sm flex-col items-center gap-2">
        {icon && <div className="text-muted-foreground [&_svg]:size-6">{icon}</div>}
        <div className="text-[14px] font-medium">{title}</div>
        {children && <div className="text-[12.5px] text-muted-foreground">{children}</div>}
        {action && <div className="mt-2">{action}</div>}
      </div>
    </div>
  )
}

// ----------------------------------------------------------------------------------------------- status
export type Tone = "good" | "warn" | "bad" | "idle" | "info"
const TONE: Record<Tone, string> = {
  good: "bg-success", warn: "bg-warning", bad: "bg-destructive", idle: "bg-muted-foreground/50", info: "bg-info",
}
export function Dot({ tone, pulse }: { tone: Tone; pulse?: boolean }) {
  return (
    <span className="relative inline-flex size-2 shrink-0" aria-hidden>
      {pulse && <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-50 motion-reduce:hidden", TONE[tone])} />}
      <span className={cn("relative inline-flex size-2 rounded-full", TONE[tone])} />
    </span>
  )
}

export function Pill({ tone = "idle", children, title, className }: { tone?: Tone; children: ReactNode; title?: string; className?: string }) {
  const cls: Record<Tone, string> = {
    good: "bg-success/12 text-success ring-success/25",
    warn: "bg-warning/12 text-warning ring-warning/30",
    bad: "bg-destructive/12 text-destructive ring-destructive/25",
    idle: "bg-muted text-muted-foreground ring-border",
    info: "bg-info/12 text-info ring-info/25",
  }
  const body = <span className={cn("inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-[12px] font-medium ring-1 ring-inset", cls[tone], className)}>{children}</span>
  if (!title) return body
  return <Tooltip><TooltipTrigger asChild>{body}</TooltipTrigger><TooltipContent className="max-w-xs">{title}</TooltipContent></Tooltip>
}

/** Evidence labels used everywhere: what was measured, recorded, only built, not run, or rejected. */
export function EvidenceLabel({ label }: { label: string }) {
  const map: Record<string, { tone: Tone; icon: ReactNode; text: string }> = {
    VERIFIED: { tone: "good", icon: <CircleCheck className="size-3.5" />, text: "Verified" },
    RECORDED: { tone: "info", icon: <CircleDashed className="size-3.5" />, text: "Recorded" },
    EXPERIMENTAL: { tone: "warn", icon: <Sparkles className="size-3.5" />, text: "Experimental" },
    "NOT RUN": { tone: "idle", icon: <CircleDashed className="size-3.5" />, text: "Not run" },
    REJECTED: { tone: "bad", icon: <CircleX className="size-3.5" />, text: "Rejected" },
  }
  const m = map[label] ?? { tone: "idle" as Tone, icon: null, text: label }
  return <Pill tone={m.tone}>{m.icon}{m.text}</Pill>
}

const SUPPORT: Record<string, { tone: Tone; short: string }> = {
  "Fully Supported": { tone: "good", short: "Supported" },
  "Experimentally Supported": { tone: "warn", short: "Experimental" },
  "Requires Training": { tone: "idle", short: "Needs training" },
  Unsupported: { tone: "bad", short: "Unsupported" },
}
export function SupportPill({ level, why }: { level: string; why?: string }) {
  const s = SUPPORT[level] ?? { tone: "idle" as Tone, short: level }
  return <Pill tone={s.tone} title={why ? `${level}: ${why}` : level}>{s.short}</Pill>
}

// ----------------------------------------------------------------------------------------------- cards
const FORM_WORD: Record<Variant, string> = { base: "Normal", evo: "Evo", hero: "Hero" }

export function FormBadge({ variant, verified = true, className }: { variant: Variant; verified?: boolean; className?: string }) {
  if (variant === "base") return null
  const evo = variant === "evo"
  return (
    <span className={cn("inline-flex h-5 items-center gap-1 rounded-full px-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-form-foreground shadow-sm",
      evo ? "bg-evo" : "bg-hero", !verified && "outline-1 outline-dashed outline-offset-2 outline-foreground/70", className)}
      title={verified ? undefined : "Unverified: only in the game files, not seen in public decks or published art. Not used for automatic play."}>
      {evo ? <Sparkles className="size-3" aria-hidden /> : <Crown className="size-3" aria-hidden />}
      {evo ? "Evo" : "Hero"}{!verified && <span className="sr-only"> (unverified)</span>}
    </span>
  )
}

/** Elixir cost: a blue drop with the number, readable in both themes (white on blue, 5:1 or better). */
export function Elixir({ cost, className }: { cost: number | null | undefined; className?: string }) {
  if (cost == null) return null
  return (
    <span className={cn("inline-flex h-5 min-w-5 items-center justify-center gap-0.5 rounded-full bg-elixir px-1 text-[11px] font-bold leading-none text-white shadow-sm ring-1 ring-white/40", className)}
      role="img" aria-label={`${cost} elixir`}>
      <Droplet className="size-2.5 fill-white/85" aria-hidden />{cost}
    </span>
  )
}

/** A card picture (display set) with its cost and form.
 *  A form without its own original picture is NEVER shown as if the normal card were its picture: the normal card is
 *  faded behind a "No Evo art" label. A low-resolution screen capture (vision set) carries a camera mark. */
export function CardArt({ file, name, cost, variant = "base", exact = true, verified = true, art, size = 72, className, showName = false, fluid = false }: {
  file: string | null | undefined; name: string; cost?: number | null; variant?: Variant; exact?: boolean; verified?: boolean
  art?: Art | null; size?: number; className?: string; showName?: boolean; fluid?: boolean
}) {
  const [broken, setBroken] = useState(false)
  const url = fileUrl(file)
  const h = Math.round(size * 1.2)
  const noArt = variant !== "base" && !exact
  const capture = art === "capture" || (!!file && file.startsWith("assets/royale/cards/"))
  const small = size < 70
  return (
    <figure className={cn("relative flex shrink-0 flex-col items-center", fluid && "min-w-0 shrink", className)} style={fluid ? { maxWidth: size, width: "100%" } : { width: size }}>
      <div className="relative w-full" style={fluid ? { aspectRatio: "302 / 363" } : { width: size, height: h }}>
        {url && !broken ? (
          <img src={url} alt={noArt ? `${name}: no ${FORM_WORD[variant]} art` : `${name}${variant !== "base" ? ` (${FORM_WORD[variant]})` : ""}`}
            width={size} height={h} loading="lazy" decoding="async" onError={() => setBroken(true)}
            className={cn("size-full object-contain drop-shadow-sm", noArt && "opacity-30 grayscale", capture && "rounded-[10%]")} />
        ) : (
          <div className="flex size-full flex-col items-center justify-center gap-1 rounded-lg bg-muted p-1 text-center text-[10px] leading-tight text-muted-foreground">
            <ImageOff className="size-4" aria-hidden />{small ? null : <span>No art</span>}
          </div>
        )}
        {noArt && (
          <Tooltip><TooltipTrigger asChild>
            <span className="absolute inset-0 flex flex-col items-center justify-center gap-0.5 text-center">
              <ImageOff className={cn("text-foreground/70", small ? "size-3.5" : "size-4")} aria-hidden />
              {!small && <span className="rounded-md bg-background/85 px-1.5 py-0.5 text-[10.5px] font-semibold leading-tight text-foreground">No {FORM_WORD[variant]} art</span>}
            </span>
          </TooltipTrigger>
            <TooltipContent className="max-w-[240px]">{verified ? `The game has this ${FORM_WORD[variant]} form, but no original picture of it is available yet. The faded picture is the normal card.` : `Unverified form, and no original picture of it. The faded picture is the normal card.`}</TooltipContent></Tooltip>
        )}
        {capture && !noArt && (
          <Tooltip><TooltipTrigger asChild>
            <span className="absolute -right-1 -top-1 flex size-5 items-center justify-center rounded-full bg-background text-muted-foreground shadow-sm ring-1 ring-border" role="img" aria-label="Screen capture: no original art">
              <Camera className="size-3" aria-hidden />
            </span>
          </TooltipTrigger><TooltipContent className="max-w-[240px]">No original card art is available: this is a low-resolution capture from the game screen.</TooltipContent></Tooltip>
        )}
        <Elixir cost={cost} className="absolute -left-1 -top-1" />
        {variant !== "base" && (
          <span className="absolute inset-x-0 -bottom-1 flex justify-center"><FormBadge variant={variant} verified={verified} /></span>
        )}
      </div>
      {showName && <figcaption className="mt-1.5 w-full truncate text-center text-[11.5px] text-muted-foreground" title={name}>{name}</figcaption>}
    </figure>
  )
}

/** Champion mark (a Champion is a card of its own, not a Hero form). */
export function ChampionBadge({ className }: { className?: string }) {
  return <span className={cn("inline-flex h-5 items-center rounded-full border border-champion/60 px-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-champion", className)}>Champion</span>
}

export function DeckStrip({ pictures, size = 56, className }: { pictures: { file: string | null; name: string; cost: number | null; variant: Variant; exact: boolean; art?: Art | null; verified?: boolean }[]; size?: number; className?: string }) {
  return (
    <div className={cn("grid grid-cols-8 justify-items-center gap-x-1.5", className)}>
      {pictures.map((p, i) => <CardArt key={i} {...p} size={size} fluid />)}
    </div>
  )
}

export { Badge }

/** Segmented choice (radiogroup). Used instead of Tabs when there are no tab panels. */
export function Seg({ value, set, items, label }: { value: string; set: (v: string) => void; items: { k: string; n: string }[]; label?: string }) {
  return (
    <div className="inline-flex rounded-lg bg-muted p-[3px]" role="radiogroup" aria-label={label}>
      {items.map((i) => (
        <button key={i.k} type="button" role="radio" aria-checked={value === i.k} onClick={() => set(i.k)}
          className={cn("h-7 rounded-md px-2.5 text-[12.5px] font-medium text-muted-foreground transition-colors", value === i.k && "bg-card text-foreground shadow-sm")}>{i.n}</button>
      ))}
    </div>
  )
}

