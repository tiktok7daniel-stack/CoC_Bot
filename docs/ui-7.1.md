# Clash Farmer Ultimate 7.1.0-dev: web interface

Branch `local/ultimate-7.1-ui` (from `local/ultimate-7.0` @ 5ccdf61; restore tag `backup/pre-ui-5ccdf61`).
Not installed, not pushed. The stable install (`Desktop\src`) was not touched.

## What changed

- **Web face**: React 19 + TypeScript + Vite in `web/`, built to `web/dist/` and loaded **from disk** in Qt WebEngine
  inside the same window (`src/qt_ui/web/window.py:WebWindow`, a subclass of the Qt Ultimate window). No server, no
  network. Everything that starts, stops, plays and trains is the existing Qt code; the page talks to it through a
  QWebChannel object `cf` (`src/qt_ui/web/bridge.py`). The Qt Ultimate face stays in the window as the "workbench"
  (Training Lab, CRForge / FirstLight, Live view, logs) with a "Back" button.
- **Start**: the Ultimate window opens the web face when `web/dist/index.html` exists and Qt WebEngine imports
  (`qt_ui/app.py:web_face`). `CF_WEB=0` or any import failure opens the Qt face as before.
- **Data**: `src/qt_ui/web/api.py` (read-only calls on the existing systems: card table, deck library, models,
  training, CRForge results, knowledge, history, replays, performance, device scan). Window actions run on the Qt
  thread and drive the manager's own widgets; data calls run on a worker thread.
- **Cards**: one central table (`royale/card_intel.py`); forms (Normal / Evolution / Hero) from the 16.635.1 game
  data. Champions have no hero form. Forms only seen in meta decks are shown as *not verified*. Deck slot limits
  (evo <= 2, hero <= 2, together <= 3) are **inferred** from the 184 meta decks, not an official rule, and labelled so.
- **Deck builder**: each base card once; a card with forms opens a small chooser with each real form's picture;
  slot limits enforced live; check against the model's support.
- **Deck library**: 686 -> 681 decks after removing exact duplicates (same cards *and* forms; different evo/hero
  configurations are kept). "In the library" and "a model plays it" are separate (support levels).
- **Display pictures**: `assets/royale/display/` (176 PNG, 302x363 RGBA), separate from vision/training pictures
  (`assets/royale/cards/`, unchanged). Manifest with sha256, source commit and licence; `scripts/build_display_assets.py --check`.
- **Emulator tools**: MuMuManager / LDPlayer consoles are now started without our Qt environment variables
  (`mumu_runtime.external_env`). Found because offscreen tests made MuMuManager show a "no Qt platform plugin" dialog.

## Tools: installed, versions, where, used for

| Tool | Version | Where | Used for |
|---|---|---|---|
| UI/UX Pro Max (skill/plugin) | marketplace `nextlevelbuilder/ui-ux-pro-max-skill` | `~/.claude/plugins/cache/ui-ux-pro-max-skill` | design system recommendation (style, colours, type, a11y rules) |
| shadcn/ui (CLI 4.24, style radix-nova) | components copied into `web/src/components/ui` | `web/components.json` | sidebar, table, dialog, sheet, popover, command, select... |
| Radix (`radix-ui`) | 1.8.4 | npm | primitives under shadcn |
| Lucide (`lucide-react`) | 1.89.0 | npm | every icon (SVG) |
| Inter (`@fontsource-variable/inter`) | 5.3.1 | npm (bundled, offline) | type |
| Motion (`motion`) | 15.0.2 | npm | page enter, numbers; `MotionConfig reducedMotion="user"` |
| Magic UI | copied: `number-ticker`, `dot-pattern` | `web/src/components/ui` | animated numbers, empty states (MIT) |
| TanStack Table | 9.3.1 | npm | sortable tables |
| Recharts | 3.11.3 | npm | Performance charts |
| Tailwind CSS | 4.3.5 | npm | styling with one token file `web/src/index.css` |
| Playwright | 1.65.2 + Chromium | npm, `~/AppData/Local/ms-playwright` | page/flow/size tests, screenshots |
| axe-core (`@axe-core/playwright`) | 4.14.1 | npm | WCAG 2 A/AA checks in every page test |
| Storybook | 11.0.3 (`@storybook/react-vite`, addon-docs) | `web/.storybook` | component stories on real card data |

Licences (from the lockfile, 570 packages): MIT 475, Apache-2.0 32, ISC 26, BSD 12, OFL-1.1 (Inter), BlueOak/0BSD/CC0;
MPL-2.0 only in build/test tools (lightningcss for Tailwind, axe-core) and CC-BY-4.0 in caniuse-lite (build data):
none of these is shipped in `web/dist`. Lockfile: `web/package-lock.json` (committed). Removed after review: unused shadcn
components (alert, dropdown, switch, tabs, toggle, toggle-group, circular progress).

## Card pictures: sources and rights

- Used: **RoyaleAPI/cr-api-assets** at commit `b4530a1043b213ee2baf9c50a3d0d7fae22c2313`, byte copies, no upscaling,
  no generated images. Rights: Supercell Fan Content Policy (fan, **non-commercial**, not endorsed by Supercell).
  Selling the app would need Supercell's permission: flagged, not solved.
- Official API `iconUrls` (medium / evolutionMedium / heroMedium): **NOT RUN**, needs a developer key on DANIEL's
  account; no key is stored in the app.
- Supercell Fankit: not used (needs a login).
- 13 forms have no picture yet: the base picture is shown with the form badge and a tooltip (manifest `missing_forms`).

## Commands

```
cd web
npm ci                         # exact versions from the lockfile
npm run build                  # -> web/dist (what the app loads)
npx playwright install chromium
python ../scripts/web_bridge_server.py --port 8765   # same data over HTTP for tests (another terminal)
npx playwright test            # 39 tests: 14 pages x 2 themes (+axe), flows, 4 window sizes
npm run storybook              # stories at http://localhost:6006
npx storybook build -o ../../intel-results/v710/storybook-static
STORYBOOK_URL=http://127.0.0.1:6007 npx playwright test e2e/storybook.spec.ts   # 12 story tests (+axe)
```
Python: `tests/test_web_face.py` (real WebWindow offscreen, in its own process), `tests/test_external_env.py`.
Performance: `python scripts/ui_perf.py qt|web OUT.json --idle 15`.

## Results (2026-12-08)

| Check | Result | Label |
|---|---|---|
| Python suite | 686 passed, 11 skipped | VERIFIED |
| Playwright | 39/39, three runs in a row | VERIFIED |
| axe (serious/critical) | 0 on 14 pages x 2 themes and 12 stories | VERIFIED |
| Storybook stories | 12/12 render, no console errors, no broken pictures | VERIFIED |
| Web face in the real window | loads from disk 3.9 s, channel answers, state push, actions, workbench | VERIFIED (offscreen) |
| Live play with the web face | not run (no matches in this phase) | NOT RUN |
| AI decision latency unaffected | model runs in its own process (`PlayProcess`) | INFERRED |

Performance, same script, offscreen, software rendering (`--disable-gpu`), after an 8 s settle:

| | Qt face | Web face |
|---|---|---|
| Window build | 2.82 s | 3.54 s (first paint 3.88 s) |
| Memory (incl. children) | 302 MB | 506 MB (+~200 MB Chromium) |
| Idle CPU (one core) | 2.3 % | 3.0 % (renderer 0.0 %) |
| Page switch median / max | 58 / 150 ms | 31 / 160 ms |

Fixed on the way (found by the tests or the screenshots): React's 300 ms Suspense throttle on first page visits
(pages now prefetched and rendered directly), exit-fade delay, state pushed every second even when unchanged,
colour contrast of status pills, ARIA on deck filters and on the loading state, command palette crash, champions
labelled "Hero" in the card sheet, deck strip wrapping, test server sharing its port with stale copies.

## Known limits

- Memory: the web face costs about 200 MB more than the Qt face.
- Real-GPU rendering on DANIEL's desktop not measured (tests are offscreen with software rendering).
- Pictures for 13 forms missing; Ronin has no picture at all (name shown).
- Deck slot limits are inferred, not official.
