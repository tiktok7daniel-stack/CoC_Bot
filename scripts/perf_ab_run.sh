#!/bin/bash
# Copy of intel-results/v613/perf/run_ab.sh (6.13 Phase 2 runs). Run it from the results folder: it writes there.
# Interleaved A/B/C (old = 6.12.0; cache = 6.13 shadow off; new = 6.13 with the BattleState shadow)
# Interleaved A/B of the frame pipeline: 6.12.0 (Clash-Farmer-Unified 02fc0f9) vs 6.13.0-dev (Clash-Farmer-Intel),
# same recordings, alternating order each round so machine load hits both. Resumable: a run with report.json is skipped.
cd "$(dirname "$0")"
PY=C:/CoC_Bot-ccr-d344ab20-onpy71/Clash-Farmer-AI-dev/.venv/Scripts/python.exe
OBS=C:/CoC_Bot-ccr-d344ab20-onpy71/Clash-Farmer-Intel/scripts/perf_observatory.py
A=C:/CoC_Bot-ccr-d344ab20-onpy71/Clash-Farmer-Unified
B=C:/CoC_Bot-ccr-d344ab20-onpy71/Clash-Farmer-Intel
for round in 1 2 3; do
  for rec in tc1 phl; do
    src=C:/AI/clash-ai/runs/crbot-ab97/$([ $rec = tc1 ] && echo tc1_late.mkv || echo phone_late.mkv)
    if [ $((round % 2)) = 1 ]; then order="old new"; else order="new old"; fi
    for v in $order; do
      for shadow in $([ $v = old ] && echo 1 || echo "0 1"); do
      tag=$v; [ $v = new ] && [ $shadow = 0 ] && tag=cache
      label=$tag-$rec-r$round
      [ -f "$label/report.json" ] && continue
      tree=$([ $v = old ] && echo $A || echo $B)
      CF_BATTLE_STATE_SHADOW=$shadow env -u PYTHONHOME -u PYTHONPATH $PY $OBS "$(pwd -W)" --source $src --tree $tree --label $label > $label.out 2>&1
      echo "$label exit $?"
      done
    done
  done
done
