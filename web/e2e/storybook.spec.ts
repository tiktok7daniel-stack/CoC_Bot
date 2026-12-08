import { test, expect } from "@playwright/test"
import AxeBuilder from "@axe-core/playwright"

// Runs against a static Storybook build: STORYBOOK_URL=http://127.0.0.1:6007 npx playwright test e2e/storybook.spec.ts
const SB = process.env.STORYBOOK_URL
const STORIES = ["card-forms", "deck", "badges", "stats", "segmented", "states"]
test.skip(!SB, "set STORYBOOK_URL to a built Storybook")

for (const theme of ["light", "dark"]) {
  for (const s of STORIES) {
    test(`story ${s} (${theme})`, async ({ page }) => {
      const errors: string[] = []
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()) })
      page.on("pageerror", (e) => errors.push(e.message))
      await page.goto(`${SB}/iframe.html?id=clash-farmer-kit--${s}&viewMode=story&globals=theme:${theme}`)
      await expect(page.locator("#storybook-root")).not.toBeEmpty()
      await page.waitForLoadState("networkidle")
      const broken = await page.locator("img").evaluateAll((imgs) => imgs.filter((i) => !(i as HTMLImageElement).naturalWidth).length)
      expect(broken, "pictures that did not load").toBe(0)
      await page.screenshot({ path: `../../intel-results/v710/screens/story-${theme}-${s}.png` })
      const axe = await new AxeBuilder({ page }).include("#storybook-root").withTags(["wcag2a", "wcag2aa"]).analyze()
      expect(axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([])
      expect(errors).toEqual([])
    })
  }
}
