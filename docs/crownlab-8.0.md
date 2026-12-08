# Crownlab 8.0.0-dev (branch `local/ultimate-7.1-ui`, local only)

Restore points: tags `backup/pre-crownlab-13f6c84`, `backup/pre-phase1-03ce9e2`. Settings stay in `~/.CoC_Bot`.

## What changed

- **Name**: Clash Farmer Ultimate -> Crownlab (window, title bar, splash, page title). No logo anywhere (text only).
- **Window**: frameless, title bar drawn by the page in the theme (`web/src/components/cf/titlebar.tsx`), buttons
  Full screen (F11) / Minimize / Maximize-Restore / Close, drag, double-click maximize, 8 resize edges, place saved
  in `~/.CoC_Bot/crownlab_window.json` (screen checked), F11 / Escape.
- **Startup**: `src/startup_status.py` writes real stages to the file the launcher names (`CF_STARTUP_STATUS`); the
  launcher (`scripts/launcher/ClashFarmerLauncher.cs`, built as `Crownlab.exe`) shows a themed splash with the real
  version and closes it on "ready", or shows the error and log path. No timer.
- **Sidebar**: Home, Play, Live, Decks, Cards, AI Models, FirstLight, CRForge, Replays & History, Device, Settings.
  Old Training Lab / Simulation pages archived in `web/archive/` (old routes redirect).
- **Decks**: labels Trained / Compatible / Simulation / Custom / Untested; meta, featured and archive decks are archived
  (tab "Archived"), not deleted. The active list and the archive each keep their own row per composition.
- **Unified Game State** (`src/royale/game_state.py`): screen vision, CRForge seat view and the CRForge Game Observer
  (ground truth of the local simulator) in one shape; fidelity of the seat view against the observer. Memory reading
  of the real game is listed as not supported (screen-only project; the game's terms and protections).
- **Readiness and versions** (`src/royale/readiness.py`): per model engine / integrity / data version / deck; component
  statuses Available / Compatible / Verified / Unsupported / Update required / Not tested; game version read-only via
  ADB dumpsys on request.
- **Jobs** (`src/royale/jobs.py`): simulator watch / replay / compare / train runs as our own child processes with
  checked arguments, stopped with the window. Training is ready but never started by itself.

## CRForge's own window, as a part of Crownlab

DANIEL's request: CRForge's simulation must look and work exactly as CRForge's own, inside Crownlab, not redrawn and
not a second window stuck beside it.

- `src/qt_ui/web/crforge_embed.py`: starts CRForge's libGDX visualizer (`royale/crforge_view.py` for battles with
  models, CRForge's plain launcher for its own defaults, `--replay` for its replay viewer), finds its window by process
  id and makes it a **child window** of Crownlab's (Win32 `SetParent`, `WS_CHILD`, no caption/frame, no taskbar
  button) inside a native area (`ChildHost`) of the page. It moves, minimizes and closes with Crownlab; another page or
  tab hides it without closing it; when the page scrolls it is clipped below the header (its full size is kept).
- The page (`web/src/components/cf/crforge-window.tsx`) only reserves the place and sends its rectangle; it draws no
  arena. Controls: Battle (blue / red player: a model or By hand, both decks), Visualizer (CRForge as it starts
  itself), Replay (CRForge examples and saved CRForge replays); Pause / Resume / Restart for model battles; Close.
  Everything inside is CRForge's: Pause [Space], Step, Restart [R], speed, Deploy, Inspect, overlays, unit
  inspector, recent events, session and data details.
- Used in CRForge > Visualizer and FirstLight > Battles & evaluation. My earlier redrawn battle canvas is archived in
  `web/archive/battle-view.tsx` and `web/archive/sim-runner.tsx`.
- The Game Observer comparison runs without a window (CRForge > Game state > Run observer battle).

Verified in the real app (`scripts/shoot_crownlab.py OUT --only --crforge`, light theme, 2026-12-08):
model battle board vs random on Hog 2.6 opened in 4.6 s, `GetParent` = Crownlab's area, hidden on another tab and
shown again, moved with Crownlab, finished a battle (score 1-0-0), closed with no process left; plain visualizer opened
in 1.6 s. Screenshots: `../intel-results/v800/crforge/`.

## Tests

Python 711 passed, 14 skipped (offscreen); `tests/test_crownlab.py` + `tests/test_web_face.py` with real windows
20 passed, 1 skipped (the CRForge observer battle runs with `CF_CRFORGE_TESTS=1`); Playwright 35 passed (Storybook
skipped without its server).

## Not done yet

Package update in `C:\Clash Farmer Ultimate 7.1` and the Desktop shortcut, dark-theme app screenshots, card pictures
for Barbarian King / Archer Queen Evo (no official link), KB handoff. Nothing pushed.
