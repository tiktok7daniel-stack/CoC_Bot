# Obsidian Native UI — Controlled Integration Boundary

Branch: `research/obsidian-native-ui` (branched from `ccr-d344ab20-onpy71` @ `d5d90d2`)
Status: Isolated standalone QML shell + verified offline catalog/research/preferences browser. Production `src/qt_ui/` is preserved untouched.

## 1. Architectural Separation
- **Production UI (`src/qt_ui/`)**:
  - PySide6 Widgets (`MainWindow`, `Sidebar`, `TopCommandBar`, `QStackedWidget` screens).
  - Connected to `gui_server.py` via `src/qt_ui/api.py` (`Api`, `Poller`, `status_key`) and `src/qt_ui/store.py` (`Store` managing `QSettings("CoC_Bot", "CoC_Bot_v4")`, `APP`, and per-account `S`).
- **Obsidian QML UI (`obsidian_ui/obsidian_native_08/`)**:
  - Standalone PySide6 Qt Quick / QML shell (`qml/Main.qml`, `main.py`, `state.py`, `presentation.py`, `archive.py`).
  - Uses isolated JSON preference storage (`--settings` or `QStandardPaths.AppConfigLocation/preferences.json`), never touching `CoC_Bot` `QSettings` or `configs.py`.
  - Runs strictly offline against SHA-256-pinned `evidence/comparisons.json` and `evidence/restore.json` plus placeholder `catalog.json`.

## 2. Planned Bridge Contract (For Future Approved Opt-In Integration)
To integrate Obsidian QML as an opt-in frontend (e.g. `python src/main.py --ui obsidian`) without breaking `src/qt_ui/`:
1. **Transport adapter**: Implement a QML-facing `Bridge` wrapper over `src/qt_ui/api.py` (`Api`) and `src/qt_ui/store.py` (`Store`), exposing immutable snapshots (`snapshot`) and diffed list models (`cards`) on the GUI thread.
2. **Workspace isolation**: Preserve distinct Clash of Clans (`Dashboard`, `Village`, `Attack`, `Builder Base`, `Upgrades`, `Accounts`) and Clash Royale (`Royale Home`, `Collection`, `AI`, `Training`, `Live`) state partitions.
3. **Fail-closed safety**: Retain `archive.py` hash verification for research panels, `_atomic_exclusive_nt` export protection, and corrupt-preference backup recovery (`*.recovery-*.bak`).
4. **Artwork & font rights**: Do not bundle official game sprites or proprietary fonts without rights verification.

## 3. Rollback Plan
- Instant code rollback: `git checkout ccr-d344ab20-onpy71` (or remove `obsidian_ui/`).
- Zero shared state mutations: existing `src/qt_ui/`, `src/royale/`, and user `configs.py` / `QSettings` are unmodified.

## 4. Local Validation Commands
Run from `obsidian_ui/` using the isolated environment:
```powershell
python -B -m unittest discover -s obsidian_native_08\tests -v
python -B -m unittest test_validation -v
python verify.py
python full_qa_audit.py
```
