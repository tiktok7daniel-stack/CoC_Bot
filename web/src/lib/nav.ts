export type PageKey = "dashboard" | "play" | "live" | "decks" | "cards" | "models" | "firstlight" | "crforge" | "history"
  | "device" | "settings"
export type PageProps = { go: (p: PageKey) => void }
