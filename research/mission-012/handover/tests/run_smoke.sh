#!/usr/bin/env bash
# Smoke tests after runtime/install.sh. Run from the package root. Exit 1 if any step FAILS.
set -u; ROOT=$(pwd); PY=$ROOT/.venv/bin/python; cd simulator/workspace; F=0; T=research/mission-012/tests; S=research/mission-012/scripts
mkdir -p "$ROOT/smoke_out"
st() { n=$1; shift; "$@" > "$ROOT/smoke_out/$(echo $n | tr ' /' '__').log" 2>&1 && echo "PASS  $n" || { echo "FAIL  $n (see smoke_out/)"; F=$((F+1)); }; }
st "sim numerics tests"   $PY -B -m unittest $T/test_sim_numerics.py
st "sim A2 tests"         $PY -B -m unittest $T/test_sim_a2.py
st "runner tests"         $PY -B -m unittest $T/test_runner.py
st "research view tests"  $PY -B -m unittest $T/test_research_view.py
st "state encoding M020"  $PY -B $S/mission020_state.py . "$ROOT/smoke_out/m020_state.json"
st "diagnostics M021"     $PY -B $S/mission021_diag.py . "$ROOT/smoke_out/m021_diag.json"
if ls assets/royale/engine/clash_royale_env*.so >/dev/null 2>&1; then
  st "native engine M019" $PY -B $S/mission019_native.py . "$ROOT/smoke_out/m019_native.json"
else echo "SKIP  native engine M019 (no engine for this Python)"; fi
st "research view"        $PY -B research/mission-012/research_cli.py view --out "$ROOT/smoke_out"
echo "failures: $F"; [ $F -eq 0 ]
