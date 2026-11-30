#!/usr/bin/env bash
# Mission 018 entry point: re-runs every offline research experiment on this branch (no network, no training).
# Usage (repo root):  bash research/mission-012/run_offline_eval.sh [OUT_DIR] [YOGURT_DIR]
# YOGURT_DIR (optional) = extracted Yogurt v2 archive (CC BY 4.0, see manifests/dataset_provenance.json).
set -u
OUT=${1:-research_out}; YOG=${2:-}; mkdir -p "$OUT"; S=research/mission-012/scripts
run() { echo "== $1"; shift; "$@"; echo "   exit=$?"; }
run "policy/board functional + sim (M006)"   python3 -B $S/mission006_experiments.py . "$OUT/m006.json"
run "sim mechanics (M011)"                    python3 -B $S/mission011_sim.py . "$OUT/m011.json"
run "model inventory + dt sweep (M013)"       python3 -B $S/mission013.py . "$OUT/m013.json"
run "sim validation (M014)"                   python3 -B $S/mission014.py . "$OUT/m014.json"
run "variants A/B numerics (M015)"            python3 -B $S/mission015.py . "$OUT/m015.json"
run "final validation (M016)"                 python3 -B $S/mission016.py . "$OUT/m016.json"
run "A2 + replay membership (M018)"           python3 -B $S/mission018.py . "$OUT/m018.json"
run "regression tests (sim A/B)"              python3 -B -m unittest research/mission-012/tests/test_sim_numerics.py
run "regression tests (sim A2)"               python3 -B -m unittest research/mission-012/tests/test_sim_a2.py
if [ -n "$YOG" ]; then
  run "detector on Yogurt test (M013)"        python3 -B $S/mission013_yogurt_eval.py . "$YOG" "$OUT/m013_yogurt.json"
else
  echo "== detector on Yogurt test: SKIPPED (no YOGURT_DIR given; needs ~/.CoC_Bot/models/cr_detector_v8.onnx too)"
fi
