#!/usr/bin/env bash
# Clone AWS CardDemo (Apache-2.0) into third_party/ at the pinned commit and check GnuCOBOL.
# third_party/CARDDEMO_COMMIT is tracked in git so everyone builds the same COBOL source.
# To move to a newer CardDemo on purpose: ./scripts/setup_carddemo.sh --update
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/third_party/carddemo"
PIN="$ROOT/third_party/CARDDEMO_COMMIT"
URL="https://github.com/aws-samples/aws-mainframe-modernization-carddemo.git"

if [ ! -d "$DEST/.git" ]; then
  git clone --quiet "$URL" "$DEST"
fi

if [ "${1:-}" = "--update" ] || [ ! -f "$PIN" ]; then
  git -C "$DEST" fetch --quiet origin
  git -C "$DEST" checkout --quiet --detach origin/HEAD
  git -C "$DEST" rev-parse HEAD > "$PIN"
  echo "Pinned CardDemo commit: $(cat "$PIN")"
else
  want="$(tr -d '[:space:]' < "$PIN")"
  if [ "$(git -C "$DEST" rev-parse HEAD)" != "$want" ]; then
    git -C "$DEST" cat-file -e "$want^{commit}" 2>/dev/null || git -C "$DEST" fetch --quiet origin
    git -C "$DEST" checkout --quiet --detach "$want"
  fi
  echo "CardDemo at pinned commit $want"
fi

if ! command -v cobc >/dev/null 2>&1; then
  echo "GnuCOBOL not found. Install with: brew install gnucobol  |  sudo apt install gnucobol" >&2
  exit 1
fi
cobc --version | head -1

echo "Batch programs (core app/cbl):"
find "$DEST/app/cbl" -iname 'CB*.cbl' -exec basename {} \; | sort
