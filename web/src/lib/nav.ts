export type PageKey = "dashboard" | "play" | "live" | "decks" | "cards" | "models" | "training" | "simulation" | "replays"
  | "history" | "performance" | "knowledge" | "device" | "settings"
export type PageProps = { go: (p: PageKey) => void }
