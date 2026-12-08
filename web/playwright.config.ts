import { defineConfig, devices } from "@playwright/test"

// The page is served WITH REAL DATA by scripts/web_bridge_server.py (started below unless one already runs).
// Live actions (Start, model choice...) need the Qt app; the app itself is tested by tests/test_web_face.py.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["json", { outputFile: "test-results/report.json" }]],
  use: { baseURL: "http://127.0.0.1:8765", ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, contextOptions: { reducedMotion: "reduce" } },
  webServer: {
    command: "python ../scripts/web_bridge_server.py --port 8765",
    url: "http://127.0.0.1:8765/",
    reuseExistingServer: true,
    timeout: 60_000,
  },
})
