#!/usr/bin/env bash
# Clone AWS CardDemo (Apache-2.0) into third_party/ and check GnuCOBOL.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/third_party/carddemo"

if [ ! -d "$DEST" ]; then
  git clone --depth 1 https://github.com/aws-samples/aws-mainframe-modernization-carddemo.git "$DEST"
  git -C "$DEST" rev-parse HEAD > "$ROOT/third_party/CARDDEMO_COMMIT"
  echo "Pinned CardDemo commit: $(cat "$ROOT/third_party/CARDDEMO_COMMIT")"
else
  echo "CardDemo already present at $DEST"
fi

if ! command -v cobc >/dev/null 2>&1; then
  echo "GnuCOBOL not found. Install with: brew install gnucobol  |  sudo apt install gnucobol" >&2
  exit 1
fi
cobc --version | head -1

echo "Batch programs found:"
find "$DEST/app" -iname 'CB*.cbl' -exec basename {} \; | sort
