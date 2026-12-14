#!/usr/bin/env bash
# Reject vulnerable bootstrappers before uv can download an interpreter or wheel.
set -euo pipefail
if ! version="$(uv --version 2>/dev/null)" ||
  [[ ! "$version" =~ ^uv\ ([0-9]+)\.([0-9]+)\.([0-9]+)([[:space:]]|$) ]]; then
  echo "A verified uv 0.13.10 or newer is required before CI or pushing." >&2
  exit 1
fi
major=$((10#${BASH_REMATCH[1]}))
minor=$((10#${BASH_REMATCH[2]}))
patch=$((10#${BASH_REMATCH[3]}))
if (( major == 0 && (minor < 13 || (minor == 13 && patch < 10)) )); then
  echo "uv 0.13.10 or newer is required for GHSA-vjvj-3m3f-fgmm; use a verified patched tool before CI or pushing." >&2
  exit 1
fi
