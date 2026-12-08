import { useCallback, useEffect, useRef, useState } from "react"
import { call } from "./bridge"

/** Load one bridge call: data, error, loading, and reload(). Args are compared by value. */
export function useCall<T>(name: string, ...args: unknown[]) {
  const key = JSON.stringify(args)
  const [state, setState] = useState<{ data?: T; error?: Error; loading: boolean }>({ loading: true })
  const alive = useRef(true)
  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true }))
    call<T>(name, ...(JSON.parse(key) as unknown[]))
      .then((data) => alive.current && setState({ data, loading: false }))
      .catch((error: Error) => alive.current && setState({ error, loading: false }))
  }, [name, key])
  useEffect(() => {
    alive.current = true
    load()
    return () => { alive.current = false }
  }, [load])
  return { ...state, reload: load }
}
