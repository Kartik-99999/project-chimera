#!/bin/bash
# Verify frozen evidence bytes are unchanged since the G00 baseline.
# Usage: bash docs/engineering/verify-frozen.sh   (exit 0 = unchanged)
# Compares live git blob SHAs against FROZEN-EVIDENCE-MANIFEST.txt.
set -eu
cd "$(dirname "$0")/../.."
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT INT TERM
git ls-files -s experiments artifacts research | awk '{print $2, $4}' > "$tmp"
if diff -q <(tail -n +5 docs/engineering/FROZEN-EVIDENCE-MANIFEST.txt) "$tmp" >/dev/null; then
  echo "frozen evidence unchanged ($(wc -l < "$tmp") files)"
else
  echo "FROZEN EVIDENCE CHANGED:"
  diff <(tail -n +5 docs/engineering/FROZEN-EVIDENCE-MANIFEST.txt) "$tmp" | head -20
  exit 1
fi
