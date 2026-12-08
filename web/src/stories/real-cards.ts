// Stories use the app's real card table and display-picture manifest, never made-up cards.
import intel from "../../../assets/royale/card_intel.json"
import manifest from "../../../assets/royale/display/manifest.json"
import type { Variant } from "@/lib/types"

type Pic = { key: string; variant: string; file: string }
const pics = new Map((manifest.pictures as Pic[]).map((p) => [`${p.key}:${p.variant}`, p.file]))
const cards = intel.cards as Record<string, { name: string; cost: number | null }>

/** Same fallback as royale/display_assets.picture: own form picture, else the base picture (exact=false). */
export function real(key: string, variant: Variant = "base") {
  const c = cards[key]
  if (!c) throw new Error(`no card '${key}' in card_intel.json`)
  const own = pics.get(`${key}:${variant}`)
  const base = pics.get(`${key}:base`)
  const file = own ?? base
  return { file: file ? `assets/royale/display/${file}` : null, name: c.name, cost: c.cost == null ? null : Math.round(c.cost), variant, exact: Boolean(own) }
}

/** "Hog 2.6 (base cards)", the deck the CR-Bot model plays (assets/royale/decks). */
export const HOG_26 = ["hogrider", "cannon", "musketeer", "skeletons", "icegolem", "icespirit", "fireball", "thelog"].map((k) => real(k))
