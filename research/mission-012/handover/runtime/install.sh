#!/usr/bin/env bash
# Offline install: bash runtime/install.sh [python-executable]   (default python3). Run from the package root.
# Creates .venv, installs the pinned wheels with --no-index, places the models into the workspace, and
# (if a prebuilt engine for this Python exists, or g++ + headers are present) makes the native engine available.
set -euo pipefail
PY=${1:-python3}; ROOT=$(cd "$(dirname "$0")/.." && pwd); cd "$ROOT"
TAG=$("$PY" -c 'import sys; print("cp%d%d" % sys.version_info[:2])')
[ -d runtime/wheels/$TAG ] || { echo "no wheels for $TAG (shipped: cp310 cp311 cp312 cp313)"; exit 2; }
"$PY" -m venv .venv
.venv/bin/python -m pip install -q --no-index --find-links runtime/wheels/common --find-links runtime/wheels/$TAG -r requirements/requirements.txt
W=simulator/workspace
cp models/policy.onnx models/board.onnx models/policy.json models/board.json $W/assets/royale/
mkdir -p $W/assets/royale/models && cp models/side.onnx $W/assets/royale/models/
if ls simulator/prebuilt/clash_royale_env.cpython-${TAG#cp}*-x86_64-linux-gnu.so >/dev/null 2>&1; then
  cp simulator/prebuilt/clash_royale_env.cpython-${TAG#cp}*-x86_64-linux-gnu.so $W/assets/royale/engine/ && echo "native engine: prebuilt"
elif command -v g++ >/dev/null && [ "${BUILD_ENGINE:-1}" = 1 ]; then
  .venv/bin/python -m pip install -q --no-index --find-links runtime/wheels/common -r requirements/build-native.txt
  (cd $W && ../../.venv/bin/python third_party/clash_royale_env/build.py) && echo "native engine: built from source"
else echo "native engine: NOT available (no prebuilt for $TAG and no g++) - native steps will SKIP"; fi
.venv/bin/python runtime/verify_env.py
