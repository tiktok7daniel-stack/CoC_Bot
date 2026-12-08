import { test, expect, type Page } from "@playwright/test"
import AxeBuilder from "@axe-core/playwright"
import fs from "node:fs"

const PAGES = ["dashboard", "play", "live", "decks", "cards", "models", "training", "simulation", "replays", "history", "performance", "knowledge", "device", "settings"]
const OUT = "../../intel-results/v710/screens"
fs.mkdirSync(OUT, { recursive: true })

async function open(page: Page, key: string, theme: "light" | "dark") {
  await page.addInitScript((t) => localStorage.setItem("cf-theme", t), theme)
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(String(e)))
  page.on("console", (m) => { if (m.type() === "error" && !/favicon/.test(m.text())) errors.push(m.text()) })
  await page.goto(`/#/${key}`)
  await expect(page.locator("main h1")).toBeVisible()
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 30_000 })
  await page.waitForTimeout(700)                       // number tickers and images settle
  return errors
}

for (const theme of ["light", "dark"] as const) {
  for (const key of PAGES) {
    test(`${theme} ${key}: renders real data, no errors, accessible`, async ({ page }) => {
      const errors = await open(page, key, theme)
      await page.screenshot({ path: `${OUT}/${theme}-${key}.png`, fullPage: true })
      expect(errors, errors.join("\n")).toEqual([])
      const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze()
      const bad = axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical")
      fs.writeFileSync(`${OUT}/${theme}-${key}.axe.json`, JSON.stringify(axe.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, help: v.help, nodes: v.nodes.slice(0, 6).map((n) => ({ t: n.target, html: n.html.slice(0, 160), why: n.any[0]?.message })) })), null, 1))
      expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.help}`)).toEqual([])
    })
  }
}
