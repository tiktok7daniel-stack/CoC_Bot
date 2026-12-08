import { useApp } from "./app-state"

export function usePlayLanguage() {
  const { state } = useApp()
  const rtl = state?.language === "ar"
  return { rtl, t: (en: string, ar: string) => rtl ? ar : en }
}

