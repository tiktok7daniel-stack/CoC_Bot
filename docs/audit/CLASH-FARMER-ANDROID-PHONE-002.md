# Clash Farmer Phase 02 — Physical Android Live capture

## VERIFIED

- Version 6.9.52 is prepared on `codex/android-phone-6.9.52`, implementation `767cc89`. The update channel still points to the existing production branch. 150 regression tests passed.
- ADB detected an authorized USB REDMAGIC NX789J with Android 16. The captured display was 1216 × 2688, portrait, at 496 dpi effective density (520 dpi physical). The official `com.supercell.clashroyale` package was installed from Google Play (version code 172612006).
- Android Live uses one read-only scrcpy stream for the embedded and pop-out views. It preserves aspect ratio, reads display overrides and insets, maps model boxes back to source coordinates and displays overlays only on the matching frame. The existing emulator settings, models and training are preserved.
- Over 335 seconds of USB testing the views rendered 9,863 matching frames (29.62 FPS), with 2,189 frames carrying frame-matched overlays. Decode-to-render age was 78 ms median and 94 ms p95. A scoped phone ADB reconnect produced a 2.453 s display gap, followed by recovery to 30 FPS. The simultaneous MuMu transport remained connected.
- Real manually played Clash Royale combat was observed over USB with inference through DirectML on the host's RTX 4060. A 100-second measurement window containing combat averaged 29.95 FPS, with 1,089 frame-matched overlays and a maximum 79 ms interval between displayed frames. The model worker consumed the shared phone frame pipe and rejected an intentionally stale frame.

## BLOCKED / NOT RUN

- The USB match measurement began during the opening seconds and the final result was not documented. It does not establish a complete opening-to-result test. Independent in-game coordinate ground truth, a physical cable unplug, and verified concurrent background training were not measured.
- Wireless Debugging pairing and authorized Wi-Fi source selection are implemented. Pairing attempts timed out with the displayed temporary endpoints. ADB discovered no wireless services, Windows showed the phone as an unreachable Wi-Fi neighbor, and the pairing and debugging ports could not be reached. A network permitting direct communication between the PC and phone is required before pairing, wireless streaming and wireless recovery can be verified.
- Production publication requires approval.
