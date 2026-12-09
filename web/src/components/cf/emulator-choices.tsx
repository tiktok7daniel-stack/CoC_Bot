import { useState } from "react"
import { Check, Loader2, TabletSmartphone } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useApp } from "@/lib/app-state"
import { call } from "@/lib/bridge"

export type EmulatorCopy = {
  emulator: string; name: string; index: string; title: string; running: boolean
  adb: string | null; size: number[] | null; dpi?: number | null; android?: string | null
  royale: boolean; game_open: boolean; ok: boolean
}

export function EmulatorChoices({ copies, busy, onSelected }: {
  copies: EmulatorCopy[]; busy: boolean; onSelected: () => void
}) {
  const { app, state, refresh } = useApp()
  const [saving, setSaving] = useState("")
  const [error, setError] = useState("")
  const select = async (item: EmulatorCopy, id: string) => {
    setSaving(id)
    setError("")
    try {
      const result = await call<{ ok?: boolean; error?: string }>("select_emulator", item.emulator, item.index)
      if (!result.ok) throw new Error(result.error || "Could not choose this emulator.")
      refresh()
      onSelected()
    } catch (e) { setError((e as Error).message) }
    finally { setSaving("") }
  }
  return <div className="space-y-2" aria-label="Emulator copies">
    {copies.map((item) => {
      const id = item.emulator + ":" + item.index
      const chosen = state?.device?.emulator === item.emulator && String(state.device.index) === String(item.index)
      const usable = !item.running || (item.adb === "device" && item.royale)
      const detail = [item.android && "Android " + item.android, item.size?.join(" × "), item.dpi && item.dpi + " DPI",
        item.running && (item.adb !== "device" ? "ADB unavailable" : item.game_open ? "Clash Royale open" : item.royale ? "Clash Royale installed" : "Clash Royale missing")].filter(Boolean).join(" · ")
      return <div key={id} className="crown-copy flex-wrap" data-chosen={chosen}>
        <TabletSmartphone className="size-5 shrink-0 text-primary" aria-hidden />
        <div className="min-w-[7rem] flex-1">
          <div className="break-words text-sm font-medium">{item.title} <span className="font-normal text-muted-foreground">· {item.name}</span></div>
          {detail && <div className="text-xs text-muted-foreground tabular">{detail}</div>}
        </div>
        <span className="crown-chip" data-tone={item.running ? "good" : "idle"}>{item.running ? "Running" : "Stopped"}</span>
        {chosen ? <span className="crown-chip" data-tone="info"><Check className="size-3" />For play</span>
          : <Button size="sm" variant="outline" aria-label={"Choose " + item.name + " " + item.title}
              disabled={!app || !state?.account || !usable || busy || Boolean(saving) || state?.running || state?.analyzing}
              onClick={() => void select(item, id)}>
              {saving === id && <Loader2 className="animate-spin" />}{saving === id ? "Saving" : "Choose"}
            </Button>}
      </div>
    })}
    {!copies.length && !busy && <p className="text-sm text-muted-foreground">No emulator copy found.</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </div>
}

