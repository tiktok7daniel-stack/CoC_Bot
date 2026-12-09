// Shapes of what src/qt_ui/web/api.py returns (real data; nothing here is invented).
export type Variant = "base" | "evo" | "hero"
/** Art of a form: its own original picture, none (the game has the form, no original picture is available),
 *  a low-resolution screen capture (vision set), or nothing at all. */
export type Art = "original" | "unavailable" | "capture" | "missing"
export type Form = {
  variant: Variant; verified: boolean; why: string; picture: string | null; exact: boolean
  release?: "confirmed" | "unverified"; evidence?: string[]; art?: Art; art_source?: string | null
  official_art?: { url: string; sha256?: string; width?: number; height?: number } | null
  vision?: boolean; simulation?: boolean; models?: string[] | null; variant_id?: string
}
export type DeckPicture = { card: string; key: string | null; id: number | null; name: string; cost: number | null; variant: Variant; variant_id: string | null; file: string | null; exact: boolean; art?: Art | null; verified?: boolean }
export type Support = { level: string; models: string[]; evidence: string; why: string }
export type DeckCheck = { problems: string[]; notes: string[]; evo: number; hero: number; rules: DeckRules }
export type DeckRules = { cards: number; evo_max: number; hero_max: number; special_max: number; source: string }
export type Deck = {
  id: string; name: string; cards: string[]; card_ids: number[]; average_elixir: number | null; cycle: number | null
  archetype: string; win_condition: string; source: string; copy_url: string; models: string[]; support: Support
  variants: number; game_version: string; favorite: boolean; also_in: string[]; pictures: DeckPicture[]; check: DeckCheck
  label?: "Trained" | "Compatible" | "Simulation" | "Custom" | "Untested"; sim_models?: string[]
  unknown_cards: string[]
}
export type DecksAnswer = { decks: Deck[]; total: number; notes: string[]; matrix: Record<string, number> }
export type CardRow = {
  key: string; id: number; id_inferred?: boolean; name: string; kind: string; rarity: string; cost: number | null; hitpoints: number | null
  damage: number | null; hit_ms: number | null; range_tiles: number | null; speed: number | null; count: number | null
  air: boolean | null; ground: boolean | null; tags: string[]; forms: Form[]; playable: boolean; version: string
  source: string; cost_by_version: Record<string, number> | null; file: string | null
}
export type CardsAnswer = { meta: CardMeta; cards: CardRow[]; conflicts: { card: string; field: string; kept: unknown; why: string }[] }
export type CardMeta = { version: string; checked_against: string; count: number; playable: number; conflicts: number; sources: Record<string, string> }
export type BuilderCard = { key: string; id: number; name: string; cost: number | null; rarity: string; kind: string; file: string | null; forms: Form[] }
export type Model = { key: string; name: string; architecture: string; mode: string; status: string; ready: boolean; problem: string; trained: boolean; checkpoint: string | null; size_mb: number | null; cards: string[]; deck_name: string | null }
export type ModelsAnswer = { models: Model[]; ready: number; provider: string }
export type HistoryRow = {
  id: string; started_text: string; model: string | null; deck: string | null; device: string; mode: string
  duration_s: number | null; plays_proposed: number; result: string; crowns_for: number | null; crowns_against: number | null
  errors: Record<string, number>; inference_ms_p50: number | null; inference_ms_p95: number | null
  started?: number | null; ended?: number | null; battles?: { result: string; seconds?: number | null }[]
}
export type Totals = { sessions: number; with_result: number; wins: number; losses: number; draws: number; win_rate: number | null; crowns_for: number; crowns_against: number; plays: number }
export type EvidenceItem = { area: string; label: string; what: string; result: string; source: string }
export type Perf = { t: number; cpu_pct: number; cores: number; ram_used_pct: number; ram_total_gb: number; app_rss_mb: number; app_processes: number; gpu: { name: string; util_pct: number; mem_used_mb: number; mem_total_mb: number } | null; inference: { n: number; p50: number; p95: number; p99: number } | null }
