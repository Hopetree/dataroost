#!/usr/bin/env bash
# Build the admin console and sync SDK into server/dataroost/web/ and refresh
# the extension example vendor bundle. Development-time only: Node/pnpm are
# never required in the UOS runtime environment.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PNPM="${PNPM:-pnpm}"
if ! command -v "$PNPM" >/dev/null 2>&1; then
  if [ -x "$ROOT/.tools/node_modules/.bin/pnpm" ]; then
    PNPM="$ROOT/.tools/node_modules/.bin/pnpm"
  else
    echo "error: pnpm not found. Install pnpm or set PNPM=/path/to/pnpm." >&2
    exit 1
  fi
fi

echo "==> Building admin console (Vue 3 + Vite)"
(
  cd "$ROOT/frontend/admin"
  "$PNPM" install --frozen-lockfile
  "$PNPM" run build
)

echo "==> Building sync SDK (ESM + IIFE)"
(
  cd "$ROOT/frontend/sync-sdk"
  "$PNPM" install --frozen-lockfile
  "$PNPM" run build
)

echo "==> Refreshing extension example vendor bundles"
mkdir -p "$ROOT/frontend/examples/extension/vendor"
cp "$ROOT/server/dataroost/web/sdk/dataroost-sync.esm.js" \
  "$ROOT/frontend/examples/extension/vendor/dataroost-sync.esm.js"
mkdir -p "$ROOT/frontend/examples/minimal-timer-extension/vendor"
cp "$ROOT/server/dataroost/web/sdk/dataroost-sync.esm.js" \
  "$ROOT/frontend/examples/minimal-timer-extension/vendor/dataroost-sync.esm.js"

echo "==> Done"
echo "    admin: $ROOT/server/dataroost/web/admin"
echo "    sdk:   $ROOT/server/dataroost/web/sdk"
