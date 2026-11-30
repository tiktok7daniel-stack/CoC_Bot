#!/usr/bin/env bash
# Mission 019 runner: re-runs every published offline experiment. Each step records PASS / FAIL / SKIPPED (with the
# missing dependency). A failing step never stops the run; the aggregate exit code is 1 if any step FAILED, else 0.
# Usage: bash research/mission-012/run_offline_eval.sh [OUT_DIR] [YOGURT_DIR]     (run from the repo root)
set -u
OUT=${1:-research_out}; YOG=${2:-}; mkdir -p "$OUT"; S=research/mission-012/scripts; T=research/mission-012/tests
PY=${PYTHON:-python3}
SUMMARY="$OUT/summary.tsv"; : > "$SUMMARY"
FAILS=0

record() { printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >> "$SUMMARY"; echo "   -> $2${4:+ ($4)}"; }
run() {   # run <name> <cmd...>
  local name=$1; shift; echo "== $name"
  local t0=$SECONDS; "$@"; local rc=$?
  if [ $rc -eq 0 ]; then record "$name" PASS "$((SECONDS - t0))" ""; else record "$name" FAIL "$((SECONDS - t0))" "exit $rc"; FAILS=$((FAILS + 1)); fi
}
skip() { echo "== $1"; record "$1" SKIPPED 0 "missing: $2"; }

if ! command -v "$PY" >/dev/null 2>&1; then echo "missing dependency: $PY"; exit 2; fi

run "policy/board functional + sim (M006)" "$PY" -B $S/mission006_experiments.py . "$OUT/m006.json"
run "sim mechanics (M011)"                  "$PY" -B $S/mission011_sim.py . "$OUT/m011.json"
run "model inventory + dt sweep (M013)"     "$PY" -B $S/mission013.py . "$OUT/m013.json"
run "sim validation (M014)"                 "$PY" -B $S/mission014.py . "$OUT/m014.json"
run "variants A/B numerics (M015)"          "$PY" -B $S/mission015.py . "$OUT/m015.json"
run "final validation (M016)"               "$PY" -B $S/mission016.py . "$OUT/m016.json"
run "A2 + replay membership (M018)"         "$PY" -B $S/mission018.py . "$OUT/m018.json"
run "regression tests (sim A/B)"            "$PY" -B -m unittest $T/test_sim_numerics.py
run "regression tests (sim A2)"             "$PY" -B -m unittest $T/test_sim_a2.py
run "regression tests (runner)"             "$PY" -B -m unittest $T/test_runner.py
run "regression tests (research view)"     "$PY" -B -m unittest $T/test_research_view.py
run "component diagnostics (M021)"          "$PY" -B $S/mission021_diag.py . "$OUT/m021_diag.json"
run "state representation (M020)"           "$PY" -B $S/mission020_state.py . "$OUT/m020_state.json"

if ls assets/royale/engine/clash_royale_env* >/dev/null 2>&1; then
  run "native engine validation (M019)"     "$PY" -B $S/mission019_native.py . "$OUT/m019_native.json"
else
  skip "native engine validation (M019)" "assets/royale/engine/clash_royale_env* (build: $PY third_party/clash_royale_env/build.py)"
fi

DET="${HOME}/.CoC_Bot/models/cr_detector_v8.onnx"
if [ -z "$YOG" ]; then skip "detector on Yogurt test (M013)" "YOGURT_DIR argument (extracted Yogurt v2 archive)"
elif [ ! -d "$YOG" ]; then skip "detector on Yogurt test (M013)" "directory $YOG"
elif [ ! -f "$DET" ]; then skip "detector on Yogurt test (M013)" "$DET"
else run "detector on Yogurt test (M013)" "$PY" -B $S/mission013_yogurt_eval.py . "$YOG" "$OUT/m013_yogurt.json"; fi

echo; echo "== summary ($SUMMARY)"; column -t -s $'\t' "$SUMMARY" 2>/dev/null || cat "$SUMMARY"
"$PY" - "$SUMMARY" "$OUT/summary.json" <<'EOF'
import json, sys
rows = [l.rstrip("\n").split("\t") for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
steps = [{"step": r[0], "status": r[1], "seconds": int(r[2]), "detail": r[3]} for r in rows]
c = {k: sum(s["status"] == k for s in steps) for k in ("PASS", "FAIL", "SKIPPED")}
json.dump({"counts": c, "aggregate": "FAIL" if c["FAIL"] else "PASS", "steps": steps}, open(sys.argv[2], "w"), indent=2)
print(c)
EOF
[ $FAILS -eq 0 ] && exit 0 || exit 1
