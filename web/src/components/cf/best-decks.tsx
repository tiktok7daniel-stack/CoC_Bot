// Best decks by game mode: the 184 decks in RoyaleMind's ranking order, each with its name, archetype, RoyaleMind's
// test result (read from the RoyaleMind install on this PC, never bundled), average elixir and its 8 cards; the Evo /
// Hero cards carry the form's frame. Clicking a deck loads it into the deck editor above.
import { useState } from "react"
import { Trophy } from "lucide-react"
import { Button } from "@/components/ui/button"
import { CardArt, Empty, ErrorState, Loading, Panel, Seg } from "@/components/cf/kit"
import { useCall } from "@/lib/use-call"
import { usePlayLanguage } from "@/lib/play-language"
import { cn } from "@/lib/utils"
import type { Variant } from "@/lib/types"

type Picture = { file: string | null; name: string; cost: number | null; variant: Variant; exact: boolean; verified?: boolean; art?: "original" | "capture" | "unavailable" | null }
type Result = { winRate: number; low?: number; high?: number; games?: number } | null
export type BestDeck = { rank: number; id: string; title: string; archetype: string | null; cards: string[]; average_elixir: number | null; tests: Result; qualifying: Result; pictures: Picture[] }
type Answer = { modes: { key: string; name: string; about: string }[]; total: number; decks: BestDeck[]; source: { results: string | null; about: string } }

const STEP = 20

export function BestDecks({ onPick, selected }: { onPick: (deck: BestDeck) => void; selected?: string }) {
  const { t } = usePlayLanguage()
  const [mode, setMode] = useState("1v1")
  const [shown, setShown] = useState(STEP)
  const { data, error, loading, reload } = useCall<Answer>("best_decks", mode)
  return (
    <Panel className="gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Trophy className="size-4 text-hero" aria-hidden />
          <h2 className="font-semibold">{t("Best decks by game mode", "أفضل الديكات حسب طور اللعب")}</h2>
          {data && <span className="text-sm text-muted-foreground">{data.total} {t("decks", "ديك")}</span>}
        </div>
        {data && <Seg label={t("Game mode", "طور اللعب")} value={mode} set={(v) => { setMode(v); setShown(STEP) }} items={data.modes.map((m) => ({ k: m.key, n: m.name }))} />}
      </div>
      {data && <p className="text-[12.5px] text-muted-foreground">
        {data.source.results ? t("Ranking and test results: RoyaleMind's simulator sweep (Dec 4), read from RoyaleMind on this PC. Simulator results, not live results.", "الترتيب ونتايج الاختبار: من اختبار RoyaleMind في المحاكي (٤ ديسمبر)، متقري من RoyaleMind اللي على الجهاز. نتايج محاكي مش ماتشات حقيقية.")
          : t("RoyaleMind is not installed here, so its test results are not shown.", "RoyaleMind مش متسطب هنا، فنتايج اختباره مش ظاهرة.")}
      </p>}
      {error ? <ErrorState error={error} retry={reload} /> : loading && !data ? <Loading rows={4} /> : !data?.decks.length ? <Empty icon={<Trophy />} title={t("No decks", "مفيش ديكات")} /> : <>
        <ol className="space-y-3">
          {data.decks.slice(0, shown).map((d) => <li key={d.id}>
            <button type="button" onClick={() => onPick(d)} aria-label={`#${d.rank} ${d.title}`}
              className={cn("crown-best-deck w-full text-start", selected === d.id && "crown-best-deck-selected")}>
              <div className="flex items-start gap-3">
                <span className="crown-best-rank tabular">#{d.rank}</span>
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 break-words text-[15px] font-semibold">{d.title}</span>
                    {d.archetype && <span className="crown-best-chip">{d.archetype}</span>}
                  </div>
                  <div className="flex flex-wrap gap-2 text-[12.5px]">
                    <span className="crown-best-chip" title={d.tests?.games ? `${d.tests.games} games${d.tests.low != null ? `, ${(d.tests.low * 100).toFixed(1)}–${((d.tests.high ?? 0) * 100).toFixed(1)}%` : ""}` : undefined}>
                      {t("Tests", "اختبارات")}: <b className="tabular">{d.tests ? (d.tests.winRate * 100).toFixed(1) + "%" : "–"}</b> {t("won", "فوز")}</span>
                    <span className="crown-best-chip"><b className="tabular">{d.average_elixir != null ? d.average_elixir.toFixed(1) : "–"}</b> {t("elixir", "إكسير")}</span>
                  </div>
                  <div className="crown-deck-grid crown-best-strip" dir="ltr">
                    {d.pictures.map((p, i) => <div key={i} className="crown-best-tile">
                      <div className="crown-best-card" data-form={p.variant}>
                        <CardArt file={p.file} name={p.name} cost={p.cost} variant={p.variant} exact={p.exact} verified={p.verified} art={p.art} size={96} fluid />
                      </div>
                      <span className="crown-best-card-name" title={p.name}>{p.name}</span>
                    </div>)}
                  </div>
                </div>
              </div>
            </button>
          </li>)}
        </ol>
        {shown < data.decks.length && <div className="flex justify-center">
          <Button variant="outline" onClick={() => setShown((n) => n + STEP)}>{t("Show more", "اعرض أكتر")} ({data.decks.length - shown})</Button>
        </div>}
      </>}
    </Panel>
  )
}
