# Clash Farmer 6.9.53 — Android and emulator device integration

Development branch `codex/mobile-integration-6.9.53` · implementation commit `e2cd2e7`. Release candidate only. Production remains 6.9.50 on the existing update channel.

## Implemented

- Bot Setup has one Clash Royale device selector for Android Phone (USB), Android Phone (Wi-Fi), MuMu Player, LDPlayer and BlueStacks. Physical selection and diagnostics are separate from Clash of Clans and retain the saved emulator preference.
- Android Start opens the official activity on the selected authorized device and opens the existing Live page in the current diagnostic mode. Setup shows authorization, Android version, display dimensions and orientation. USB is the primary phone path. Wi-Fi is optional.
- The existing scrcpy decoder supplies the embedded viewer, pop-out and compatible CR-Bot analysis worker from one bounded source. Video playback is independent of AI processing. The phone supports Auto, Reduced and Native resolution settings, 30 and 60 FPS targets, optional frame-matched overlays and stale-frame rejection.
- The AI Model Manager shows eight local card images, names, forms where known, average elixir and the admitted mode. The execution engine label follows actual inference or simulator events. Model intake safeguards remain enabled.
- The existing gameplay engine's vetted play dispatch can use a supplied phone input backend. Target binding, source freshness and portrait-coordinate mapping are checked before dispatch. The existing emulator tap sequence is preserved. The phone diagnostic session has no input transport.

## VERIFIED

- 153 regression tests passed. The Qt integration fixture verified five device choices, separate phone and legacy Start routes, eight Hog 2.6 card images, one capture subscription, 84 frame-matched viewer presentations and stale-frame clearing. The 60 FPS request reached the capture provider in the fixture.
- On a recorded REDMAGIC battle frame, DirectML detection mapped Balloon and King Tower to the same visible locations at 1216 × 2688 and 724 × 1600. Their box edges differed by at most 0.4 pixels on the common 304 × 672 comparison scale. This is a geometry spot check, not an accuracy benchmark.
- The shared gameplay dispatch delivered the expected phone pixel coordinates to an isolated test transport. The tests rejected an old frame and a changed device, and verified the original two-tap order for the emulator backend.
- Previous physical USB evidence on the same REDMAGIC included 1216 × 2688 portrait streaming near 30 FPS and automatic recovery after a scoped ADB interruption. The latest USB measurement before the phone was deferred showed 593 paired presentations and a 2.594-second recovery gap.

## NOT RUN / remaining before mobile gameplay

- This candidate was not run end-to-end on a physical phone. Native 60 FPS and physical Wi-Fi throughput are unmeasured. Corporate-network Wi-Fi testing was deferred and is not a release requirement.
- A complete battle on a real authorized input target, Android transport and foreground validation, engine screen/layout parity, reconnect with in-flight input, and per-model execution qualification remain outstanding. Current phone execution is validated through the routing and coordinate checks only. Physical automation stays disabled for this candidate. The existing model safeguards and emulator gameplay path remain in place.
- Publishing the production branch requires approval.
