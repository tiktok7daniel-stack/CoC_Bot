# Strict offline restore evidence gate
The earlier outer shell runner reported 8 PASS steps; the native diagnostic subprocess actually returned exit 1 after 16 PASS lines because `royale.learn` is not present in the handover. This is a blocked full-suite result, not a fully passed native suite. The native self-test, deterministic runs, and idle runs are recorded separately and passed.

This standalone Python standard-library tool reads the saved smoke output, checks explicit verdicts and nested return codes, and records the hashes of its evidence. It does not rerun inference, train models, install software, control any client, or change the original runner or repository. It distinguishes PASS / FAIL / BLOCKED (exit 0 / 1 / 2). The evidence is from the prior clean Linux restore. This is a conservative evidence reader for this known snapshot, not an authenticated generic test-log parser or proof of coverage. A successful check is not independent model quality certification.

Actual result: 7 PASS, 0 FAIL, 1 BLOCKED; 36 completed unittest cases across four saved suites, 29 state/diagnostic verdict checks, 5 diagnostic observations. The new gate's 12 unit tests passed.

Reproduce the evidence review: `python -B gate.py evidence reproduced.json` (expected exit 2). Run the gate tests: `python -B -m unittest -v test_gate`. Remaining gaps: full repository integration suite, independent rights-cleared evaluation, Windows hardware validation. No new external files or weights downloaded.
