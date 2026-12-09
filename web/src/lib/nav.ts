export type PageKey = "dashboard" | "play" | "live" | "decks" | "cards" | "models" | "firstlight" | "crforge" | "history"
  | "matches" | "setup" | "device" | "settings"
export type PageProps = { go: (p: PageKey) => void }
