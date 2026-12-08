import { useState } from "react"
import { ScanLine } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { call } from "@/lib/bridge"
import { usePlayLanguage } from "@/lib/play-language"

export type PlayerCards = {
  name: string; tag: string; card_count: number; levels: Record<string, number>; deck: string[]; ambiguous: boolean
}

export function PlayerCardsPanel({ app, profile, onScanned, onEdit }: {
  app: boolean; profile: PlayerCards | null; onScanned: (profile: PlayerCards) => void; onEdit: () => void
}) {
  const { t } = usePlayLanguage()
  const [open, setOpen] = useState(false)
  const [tag, setTag] = useState(profile?.tag ?? "")
  const [key, setKey] = useState("")
  const [needsKey, setNeedsKey] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const scan = async () => {
    if (busy) return
    setBusy(true)
    setError("")
    try {
      const result = await call<PlayerCards & { error?: string; code?: string }>("player_scan", tag, key)
      if (result.error) {
        setNeedsKey(["no_key", "key", "ip"].includes(result.code ?? ""))
        setError(result.error)
        return
      }
      onScanned(result)
      setOpen(false)
      setNeedsKey(false)
    } catch (e) {
      setError((e as Error).message)
    } finally { setBusy(false); setKey("") }
  }
  return <section className="crown-player-cards space-y-3 rounded-xl border p-3 sm:p-4" aria-labelledby="your-cards-title">
    <h3 id="your-cards-title" className="text-sm font-semibold">{t("Your Cards", "كروتك")}</h3>
    {open ? <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void scan() }}>
      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label={t("Player tag", "معرّف اللاعب")} placeholder="#YOURTAG" dir="ltr" autoFocus autoComplete="off"
          className="max-w-44 font-mono" value={tag} onChange={(event) => setTag(event.target.value.toUpperCase())} />
        <Button type="submit" disabled={tag.trim().length < 3 || busy}>{busy ? t("Scanning…", "جاري الفحص…") : t("Scan", "افحص")}</Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={() => { setOpen(false); setKey(""); setError("") }}>{t("Cancel", "إلغاء")}</Button>
      </div>
      <p className="text-sm text-muted-foreground">{t("Find your player tag under your name in your Clash Royale profile.", "هتلاقي المعرّف تحت اسمك في بروفايل Clash Royale.")}</p>
      {needsKey && <Input type="password" autoComplete="off" aria-label="Clash Royale developer API key" placeholder="Official developer API key" value={key} onChange={(event) => setKey(event.target.value)} />}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    </form> : <div className="flex flex-wrap items-center gap-3">
      <Button size="sm" disabled={!app} onClick={() => setOpen(true)}><ScanLine />{profile ? t("Scan again", "افحص تاني") : t("Scan my cards", "افحص كروتي")}</Button>
      {profile ? <>
        <span className="text-sm text-muted-foreground"><bdi>{profile.name} {profile.tag}</bdi> · {profile.card_count} {t("cards", "كارت")}</span>
        <Button size="sm" variant="outline" disabled={profile.deck.length !== 8 || profile.ambiguous} onClick={onEdit}>{t("Load current deck", "حمّل الديك الحالي")}</Button>
        {(profile.deck.length !== 8 || profile.ambiguous) && <span className="text-sm text-muted-foreground">{t("The API did not return eight unambiguous deck slots.", "الـ API مرجّعش تمن خانات واضحة للديك.")}</span>}
      </> : <p className="text-sm text-muted-foreground">{t("Read your card levels and current deck with your player tag.", "اقرأ مستويات كروتك والديك الحالي بمعرّف اللاعب.")}</p>}
    </div>}
  </section>
}

