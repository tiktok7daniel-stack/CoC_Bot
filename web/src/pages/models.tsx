import { Bot, ExternalLink, RefreshCw, Cpu, HardDrive } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Panel, PageHeader, Pill, ErrorState, Loading, Empty, DeckStrip } from "@/components/cf/kit"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"
import { useCall } from "@/lib/use-call"
import type { DeckPicture, Model, ModelsAnswer } from "@/lib/types"
import type { PageKey } from "@/lib/nav"
import { ReadinessTable } from "@/components/cf/readiness"
import { Section } from "@/components/cf/kit"

const MODE: Record<string, string> = { crforge: "Plays in CRForge", simulator: "Simulator network", reviewed: "Reviewed checkpoint", inventory: "Listed only", replay: "Plays live" }

export default function Models({ go }: { go: (p: PageKey) => void }) {
  const { data, error, loading, reload } = useCall<ModelsAnswer>("models")
  const { app, state, refresh } = useApp()
  const ready = data?.models.filter((m) => m.ready) ?? []
  const other = data?.models.filter((m) => !m.ready) ?? []
  return (
    <div className="space-y-6">
      <PageHeader title="AI Models" description="The models installed on this PC. Every model runs locally: no account, no key, no server."
        actions={<>
          <Button variant="outline" onClick={reload}><RefreshCw /> Reload</Button>
          <Button variant="outline" disabled={!app} onClick={() => call("open_library").catch((e) => toast.error(e.message))}><ExternalLink /> Model library</Button>
        </>} />
      {data && <div className="flex flex-wrap gap-2 text-[12.5px] text-muted-foreground">
        <Pill tone="good">{data.ready} ready</Pill><Pill>{data.models.length - data.ready} need files or are listed only</Pill>
        <Pill title="Inference provider of this window's Python"><Cpu className="size-3.5" />{data.provider}</Pill>
      </div>}
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={5} /> : data && (
        data.models.length === 0 ? <Empty icon={<Bot />} title="No model installed" /> : (
          <div className="space-y-8">
            <Group title="Ready" models={ready} app={app} current={state?.model} onSelect={async (m) => {
              const i = state?.models.find((x) => x.name === m.name)?.index
              if (i == null) return
              await call("set_model", i).catch((e) => toast.error(e.message)); refresh(); go("play")
            }} />
            {other.length > 0 && <Group title="Not ready" models={other} app={app} current={state?.model} />}
            <Section title="Engine, data and readiness" description="For every model: the engine it needs, the card data it was trained on, whether its weights match the pinned release, and where it may play.">
              <ReadinessTable />
            </Section>
          </div>
        )
      )}
    </div>
  )
}

function Group({ title, models, app, current, onSelect }: { title: string; models: Model[]; app: boolean; current?: string | null; onSelect?: (m: Model) => void }) {
  return (
    <section className="space-y-3">
      <h2 className="text-[15px] font-semibold">{title} <span className="ml-1 tabular text-muted-foreground">{models.length}</span></h2>
      <div className="grid gap-4 lg:grid-cols-2">
        {models.map((m) => (
          <Panel key={m.key} className="gap-3">
            <div className="flex items-start gap-3">
              <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary"><Bot className="size-5" /></div>
              <div className="min-w-0 flex-1">
                <div className="truncate text-[14.5px] font-semibold" title={m.name}>{m.name}</div>
                <div className="truncate text-[12.5px] text-muted-foreground" title={m.architecture}>{m.architecture}</div>
              </div>
              {current === m.name ? <Pill tone="good">In use</Pill> : m.ready ? (
                onSelect && <Button size="sm" variant="outline" disabled={!app} onClick={() => onSelect(m)}>Select</Button>
              ) : <Pill tone="warn">{m.problem}</Pill>}
            </div>
            <div className="flex flex-wrap gap-1.5">
              <Pill>{MODE[m.mode] ?? m.mode}</Pill>
              {m.trained && <Pill tone="info">Trained on this PC</Pill>}
              {m.size_mb != null && <Pill><HardDrive className="size-3.5" />{m.size_mb} MB</Pill>}
              {m.deck_name && <Pill>{m.deck_name}</Pill>}
            </div>
            {m.cards.length === 8 && <ModelDeck cards={m.cards} />}
            {m.checkpoint && <div className="truncate text-[11.5px] text-muted-foreground" title={m.checkpoint}>{m.checkpoint}</div>}
          </Panel>
        ))}
      </div>
    </section>
  )
}

function ModelDeck({ cards }: { cards: string[] }) {
  const { data } = useCall<{ pictures: DeckPicture[] }>("deck_pictures", cards)
  if (!data) return <div className="h-[58px]" />
  return <DeckStrip pictures={data.pictures} size={42} className="max-w-[400px]" />
}
