#!/usr/bin/env bash
# Bakes the 3D hero fly-throughs once, at full quality (real glass transmission, full-res bloom, 2-sample motion blur):
#   scripts/reels/bake3d.sh core rack shield     (or no arguments for all three; DUR_MS=7000 by default)
# Writes footage/3d/<kind>.mp4 and footage/3d/<kind>.json (per-frame screen corners of each glass panel's face).
# Director Reels then play these frames and lay sharp HTML text on the panels (render.mjs), instead of running WebGL.
set -euo pipefail
cd "$(dirname "$0")"
DUR_MS="${DUR_MS:-7000}"
for k in "${@:-core rack shield}"; do
  for kind in $k; do
    tmp=$(mktemp -d)
    printf '{"style":"director","fps":60,"bakeMode":true,"scenes":[{"beat":"show","dur":%s,"ui":{"kind":"%s","items":["",""]}}]}' "$DUR_MS" "$kind" > "$tmp/reel.json"
    echo "baking $kind (${DUR_MS}ms)"
    REEL_SUBFRAMES=2 REEL_BAKE_JSON="footage/3d/$kind.json" node render.mjs "$tmp/reel.json" "footage/3d/$kind.mp4"
    rm -rf "$tmp"
  done
done
