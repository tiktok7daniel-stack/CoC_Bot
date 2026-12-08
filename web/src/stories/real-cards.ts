// Stories use the app's real card table and display-picture manifest, never made-up cards.
import intel from "../../../assets/royale/card_intel.json"
import manifest from "../../../assets/royale/display/manifest.json"
import forms from "../../../assets/royale/card_forms.json"
import type { Art, Variant } from "@/lib/types"

type Pic = { key: string; variant: string; file: string }
const pics = new Map((manifest.pictures as Pic[]).map((p) => [`${p.key}:${p.variant}`, p.file]))
const cards = intel.cards as Record<string, { name: string; cost: number | null }>
const registry = forms.cards as Record<string, { forms: { variant: string; art: string; art_file: string | null; release: string }[] }>

/** Same fallback as royale/display_assets.picture: own form picture, else the base picture (exact=false); art and
 *  release come from assets/royale/card_forms.json. */
export function real(key: string, variant: Variant = "base") {
  const c = cards[key]
  if (!c) throw new Error(`no card '${key}' in card_intel.json`)
  const own = pics.get(`${key}:${variant}`)
  const base = pics.get(`${key}:base`)
  const f = registry[key]?.forms.find((x) => x.variant === variant)
  const file = own ?? (f?.art === "capture" && f.art_file ? f.art_file.replace("assets/royale/display/", "") : base)
  return { file: file ? (file.startsWith("assets/") ? file : `assets/royale/display/${file}`) : null, name: c.name, cost: c.cost == null ? null : Math.round(c.cost), variant, exact: Boolean(own),
    art: (f?.art ?? null) as Art | null, verified: f ? f.release === "confirmed" : true }
}

/** "Hog 2.6 (base cards)", the deck the CR-Bot model plays (assets/royale/decks). */
export const HOG_26 = ["hogrider", "cannon", "musketeer", "skeletons", "icegolem", "icespirit", "fireball", "thelog"].map((k) => real(k))
