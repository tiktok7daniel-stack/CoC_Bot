import { createContext, useContext, useEffect, useState, type ReactNode } from "react"
import { call, inApp, onState, type AppState } from "./bridge"

type Live = { state: AppState | null; app: boolean; refresh: () => void }
const Ctx = createContext<Live>({ state: null, app: false, refresh: () => {} })

/** The live status of the app: pushed by Python once a second (in the app); absent on the test server. */
export function AppStateProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AppState | null>(null)
  const refresh = () => {
    if (inApp()) call<AppState>("state").then(setState).catch(() => {})
  }
  useEffect(() => {
    const off = onState(setState)
    refresh()
    return () => { off() }
  }, [])
  return <Ctx.Provider value={{ state, app: inApp(), refresh }}>{children}</Ctx.Provider>
}

export const useApp = () => useContext(Ctx)
