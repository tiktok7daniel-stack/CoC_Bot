import type { Meta, StoryObj } from "@storybook/react-vite"
import { Layers } from "lucide-react"
import { Button } from "@/components/ui/button"
import { CardArt, DeckStrip, Elixir, Empty, ErrorState, EvidenceLabel, FormBadge, Loading, Pill, Seg, Stat, SupportPill } from "@/components/cf/kit"
import { HOG_26, real } from "./real-cards"
import { useState } from "react"

const meta: Meta = { title: "Clash Farmer/Kit" }
export default meta
type S = StoryObj

/** Normal, Evolution and Hero forms. Valkyrie Hero and Giant Evolution have no original art: the normal card is faded
 *  behind a "No ... art" label. Minion Giant has only a screen capture (camera mark). Archer Queen is a Champion. */
export const CardForms: S = {
  render: () => (
    <div className="flex flex-wrap gap-6">
      {[real("knight"), real("knight", "evo"), real("knight", "hero"), real("valkyrie", "evo"), real("valkyrie", "hero"), real("giant", "evo"), real("miniongiant"), real("archerqueen")].map((p, i) => <CardArt key={i} {...p} size={88} showName />)}
    </div>
  ),
}

export const Deck: S = { render: () => <div className="max-w-2xl"><DeckStrip pictures={HOG_26} size={76} /></div> }

export const Badges: S = {
  render: () => (
    <div className="flex flex-wrap items-center gap-3">
      <FormBadge variant="evo" /><FormBadge variant="hero" /><FormBadge variant="evo" verified={false} /><Elixir cost={4} />
      <SupportPill level="Fully Supported" /><SupportPill level="Experimentally Supported" /><SupportPill level="Requires Training" /><SupportPill level="Unsupported" />
      {["VERIFIED", "RECORDED", "EXPERIMENTAL", "NOT RUN", "REJECTED"].map((l) => <EvidenceLabel key={l} label={l} />)}
      <Pill>neutral</Pill><Pill tone="good">good</Pill><Pill tone="warn">warn</Pill><Pill tone="bad">bad</Pill>
    </div>
  ),
}

export const Stats: S = {
  render: () => (
    <div className="grid max-w-3xl grid-cols-3 gap-3">
      <Stat label="Sessions recorded" value={20} hint="4 with a read result" />
      <Stat label="Win rate" value={0} suffix="%" hint="0W · 4L · 0D" />
      <Stat label="Not measured" value={null} hint="shown as a dash, never as 0" />
    </div>
  ),
}

export const Segmented: S = {
  render: function Render() {
    const [v, set] = useState("supported")
    return <Seg label="Deck filter" value={v} set={set} items={[{ k: "supported", n: "Playable now" }, { k: "all", n: "All" }, { k: "meta", n: "Meta" }]} />
  },
}

export const States: S = {
  render: () => (
    <div className="grid max-w-3xl gap-4">
      <Loading rows={3} />
      <Empty icon={<Layers />} title="No favourites yet" action={<Button size="sm">Build deck</Button>}>Mark a deck with the heart to keep it here.</Empty>
      <ErrorState error={new Error("needs the app")} retry={() => {}} />
    </div>
  ),
}
