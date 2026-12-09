import { test, expect } from "@playwright/test"

test("deck builder swaps fixed slots, changes actual card art and restores a draft", async ({ page }) => {
  await page.goto("/#/decks")
  const slots = page.locator("button.crown-slot")
  await expect(slots).toHaveCount(8)
  const search = page.getByRole("textbox", { name: "Search cards" })
  await search.fill("Knight")
  const knight = page.getByRole("button", { name: "Knight", exact: true })
  await expect(knight).toHaveCount(1)
  const baseArt = await knight.locator("img").getAttribute("src")
  await slots.nth(1).click()
  await knight.click()
  await expect(slots.nth(1)).toHaveAttribute("data-form", "hero")
  await expect(slots.nth(1).locator("img")).not.toHaveAttribute("src", baseArt!)
  await search.fill("Hog Rider")
  await slots.nth(3).click()
  await page.getByRole("button", { name: "Hog Rider", exact: true }).click()
  await slots.nth(1).dragTo(slots.nth(3))
  await expect(slots.nth(1)).toHaveAccessibleName(/Hog Rider/)
  await expect(slots.nth(3)).toHaveAccessibleName(/Knight/)
  await expect(slots.nth(3)).toHaveAttribute("data-form", "base")
  await expect(slots.nth(3).locator("img")).toHaveAttribute("src", baseArt!)
  await slots.nth(3).dragTo(slots.nth(2))
  await expect(slots.nth(2)).toHaveAttribute("data-form", "evo")
  await page.getByRole("button", { name: "Switch Evo or Hero" }).click()
  await expect(slots.nth(2)).toHaveAttribute("data-form", "hero")
  await page.getByRole("button", { name: "Remove card from slot 2" }).click()
  await expect(slots.nth(1)).toHaveText("Hero slot")
  await page.reload()
  await expect(page.getByRole("status").filter({ hasText: "Your unsaved changes are back" })).toBeVisible()
  await expect(slots.nth(1)).toHaveText("Hero slot")
  await expect(slots.nth(2)).toHaveAttribute("data-form", "hero")
})

test("a card is carried from Cards into a slot and back out by pointer drag", async ({ page }) => {
  await page.setViewportSize({ width: 1400, height: 1400 })
  await page.goto("/#/decks")
  const slots = page.locator("button.crown-slot")
  await expect(slots).toHaveCount(8)
  await page.getByRole("textbox", { name: "Search cards" }).fill("Valkyrie")
  const valk = page.getByRole("button", { name: "Valkyrie", exact: true })
  await page.locator("main").evaluate((node) => node.scrollTo(0, 0))
  await slots.nth(0).scrollIntoViewIfNeeded()
  const from = (await valk.boundingBox())!, to = (await slots.nth(5).boundingBox())!
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 3)
  await page.mouse.down()
  await page.mouse.move(from.x + from.width / 2 + 20, from.y + 20, { steps: 4 })
  await expect(page.locator(".crown-carried")).toHaveCount(1)
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 12 })
  await expect(slots.nth(5)).toHaveAttribute("data-over", "true")
  await expect(page.getByText(/Drop it in the slot 6 slot/)).toBeVisible()
  await page.screenshot({ path: "../../intel-results/v800/screens/flow-carry-mid.png", clip: { x: 0, y: 0, width: 1400, height: 800 } })
  await page.mouse.up()
  await expect(slots.nth(5)).toHaveAccessibleName(/Valkyrie/)
  await expect(page.locator(".crown-carried")).toHaveCount(0)
  // a short press is still a click: nothing is carried
  await slots.nth(5).click()
  await expect(slots.nth(5)).toHaveAttribute("aria-pressed", "true")
  // carried out of the deck onto Cards
  const box = (await slots.nth(5).boundingBox())!, cards = (await page.locator(".crown-card-grid").boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(cards.x + cards.width / 2, cards.y + 40, { steps: 12 })
  await page.mouse.up()
  await expect(slots.nth(5)).toHaveAttribute("data-empty", "true")
  await page.screenshot({ path: "../../intel-results/v800/screens/flow-carry.png" })
})

test("Play opens first and selecting a mode collapses the grid without starting a session", async ({ page }) => {
  await page.goto("/")
  await expect(page.locator("main h1")).toHaveText("Play")
  await page.getByRole("button", { name: "Change mode" }).click()
  const grid = page.locator(".crown-mode-grid")
  await expect(grid.getByRole("button")).toHaveCount(8)
  await expect(grid.getByRole("button", { name: /2v2/ })).toBeDisabled()
  await grid.getByRole("button", { name: /Friendly Battle/ }).click()
  await expect(grid).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Friendly Battle" })).toBeVisible()
  await expect(page.getByRole("button", { name: "Start", exact: true })).toBeDisabled()
})

test("narrow window: Decks is second and selecting a deck fills the editor above Cards", async ({ page }) => {
  await page.setViewportSize({ width: 540, height: 800 })
  await page.goto("/")
  await page.getByRole("button", { name: "Toggle navigation" }).click()
  const menu = page.getByRole("dialog", { name: "Sidebar" })
  const tabs = menu.locator('[data-sidebar="menu-button"]')
  await expect(tabs.nth(0)).toHaveText("Play")
  await expect(tabs.nth(1)).toHaveText("Decks")
  await tabs.nth(1).click()
  await expect(menu).toHaveCount(0)
  const picker = page.getByLabel("Choose a deck")
  await expect(picker.locator("option").nth(1)).toBeAttached()
  await picker.selectOption({ index: 1 })
  await expect(page.locator("button.crown-slot[data-empty=false]")).toHaveCount(8)
  await expect(page.getByRole("heading", { name: "Cards", exact: true })).toBeVisible()
  expect(await page.locator("main").evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1)
  await page.getByRole("button", { name: "Hero cards", exact: true }).click()
  await page.getByRole("textbox", { name: "Search cards" }).fill("Knight")
  await expect(page.getByRole("button", { name: "Knight", exact: true })).toHaveCount(1)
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
      await expect(page.locator("#main h1")).toBeVisible()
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
