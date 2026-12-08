import { test, expect } from "@playwright/test"

test("deck builder: one tile per card, form chooser, slot rules, live check", async ({ page }) => {
  await page.goto("/#/decks")
  await page.getByRole("button", { name: "Build deck" }).first().click()
  const dialog = page.getByRole("dialog")
  await expect(dialog.getByText("Build a deck")).toBeVisible()
  // each card once: exactly one Knight tile
  await dialog.getByLabel("Find a card").fill("Knight")
  await expect(dialog.getByRole("button", { name: /^Knight, 3 forms$/ })).toHaveCount(1)
  await dialog.getByRole("button", { name: /^Knight, 3 forms$/ }).click()
  const chooser = page.getByRole("dialog").last()
  await expect(page.getByText("Normal", { exact: true })).toBeVisible()
  await expect(page.getByText("Evolution", { exact: true }).first()).toBeVisible()
  await page.getByRole("button", { name: /Hero/ }).filter({ hasText: "Hero" }).last().click()
  await expect(dialog.getByRole("button", { name: "Remove Knight" })).toBeVisible()
  await page.screenshot({ path: "../../intel-results/v710/screens/flow-builder.png" })
  // a card without forms is added at once
  await dialog.getByLabel("Find a card").fill("Hog Rider")
  await dialog.getByRole("button", { name: "Hog Rider", exact: true }).click()
  await expect(dialog.getByRole("button", { name: "Remove Hog Rider" })).toBeVisible()
  await expect(dialog.getByText("2/8 cards").or(dialog.getByText(/avg elixir/))).toBeVisible()
  void chooser
})

test("cards: detail sheet shows forms and numbers", async ({ page }) => {
  await page.goto("/#/cards")
  await page.getByLabel("Search cards").fill("Valkyrie")
  await page.getByRole("button", { name: /Valkyrie/ }).first().click()
  const sheet = page.getByRole("dialog")
  await expect(sheet.getByText("Card ID", { exact: true })).toBeVisible()
  await expect(sheet.getByText("26000011")).toBeVisible()
  await expect(sheet.getByText("Evolution", { exact: true }).first()).toBeVisible()
  await expect(sheet.getByText("Hero", { exact: true }).first()).toBeVisible()
  await page.screenshot({ path: "../../intel-results/v710/screens/flow-card-sheet.png" })
})

test("champions have no hero form", async ({ page }) => {
  await page.goto("/#/cards")
  await page.getByLabel("Search cards").fill("Archer Queen")
  await page.getByRole("button", { name: /Archer Queen/ }).first().click()
  await expect(page.getByRole("dialog").getByText("Normal", { exact: true }).first()).toBeVisible()
  await expect(page.getByRole("dialog").getByText("Hero", { exact: true })).toHaveCount(0)
})

test("command palette and keyboard navigation", async ({ page }) => {
  await page.goto("/#/dashboard")
  await expect(page.locator("main h1")).toHaveText("Home")
  await page.keyboard.press("Control+k")
  await page.getByPlaceholder("Go to a page…").fill("crfor")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/#\/crforge/)
  await expect(page.locator("main h1")).toHaveText("CRForge")
})

test("theme switch is kept", async ({ page }) => {
  await page.goto("/#/settings")
  await page.getByRole("radio", { name: "Dark" }).click()
  await expect(page.locator("html")).toHaveClass(/dark/)
  await page.reload()
  await expect(page.locator("html")).toHaveClass(/dark/)
})

test("live actions say they need the app (no fake success)", async ({ page }) => {
  await page.goto("/#/play")
  await expect(page.getByText("Play runs inside Crownlab")).toBeVisible()
  await page.goto("/#/dashboard")
  await expect(page.getByText("Open the app to play")).toBeVisible()
})

for (const [w, h] of [[1024, 700], [1280, 800], [1920, 1080], [2560, 1440]]) {
  test(`layout at ${w}x${h}: no horizontal scroll`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h })
    for (const key of ["dashboard", "decks", "cards", "history"]) {
      await page.goto(`/#/${key}`)
      await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 30_000 })
      const overflow = await page.evaluate(() => {
        const m = document.getElementById("main")!
        return m.scrollWidth - m.clientWidth
      })
      expect(overflow, `${key} at ${w}`).toBeLessThanOrEqual(1)
    }
    await expect(page.locator("main h1")).toHaveText("Match History")
    await page.waitForTimeout(300)
    await page.screenshot({ path: `../../intel-results/v710/screens/size-${w}x${h}.png` })
  })
}

test("home shows the real totals from the match history", async ({ page, request }) => {
  const r = await (await request.post("/bridge", { data: { name: "dashboard", args: [] } })).json()
  await page.goto("/#/dashboard")
  await expect(page.getByText(String(r.data.history.sessions), { exact: true })).toBeVisible()
  await expect(page.getByText(`${r.data.history.with_result} with a read result`)).toBeVisible()
  await expect(page.getByText(`of ${r.data.decks} in the library`)).toBeVisible()
})

test("Crownlab shell: title bar with four window buttons, no logo, moved pages", async ({ page }) => {
  await page.goto("/#/dashboard")
  const bar = page.getByTestId("titlebar")
  await expect(bar).toContainText("Crownlab")
  await expect(bar.getByRole("group", { name: "Window" }).getByRole("button")).toHaveCount(4)
  await expect(page.locator("svg[viewBox='0 0 32 32']")).toHaveCount(0)          // the old crest
  await expect(page.getByRole("button", { name: "Training Lab" })).toHaveCount(0)
  await page.goto("/#/training")
  await expect(page.locator("main h1")).toHaveText("FirstLight")
  await page.goto("/#/simulation")
  await expect(page.locator("main h1")).toHaveText("CRForge")
})

test("FirstLight and CRForge sections show real models and sources", async ({ page }) => {
  await page.goto("/#/firstlight")
  await expect(page.getByText("FirstLight V4 General (step 460)")).toBeVisible({ timeout: 30_000 })
  await page.getByRole("radio", { name: "Training" }).click()
  await expect(page.getByRole("button", { name: "Start training" })).toBeDisabled()        // ready, not started
  await page.goto("/#/crforge")
  await page.getByRole("radio", { name: "Game state" }).click()
  await expect(page.getByText("Game Observer (CRForge)")).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText("Memory Reading")).toBeVisible()
  await expect(page.getByText("Not supported", { exact: true })).toBeVisible()
  // CRForge's own window is the battle view: the page leaves its place and draws no arena of its own
  await page.getByRole("radio", { name: "Visualizer" }).click()
  await expect(page.getByTestId("crforge-slot")).toBeVisible({ timeout: 30_000 })
  await expect(page.locator("main canvas")).toHaveCount(0)
  await expect(page.getByText("Opens in the app")).toBeVisible()
})
