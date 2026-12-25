#!/usr/bin/env bash
# Run the full test, build and release gate suite (development environment).
# Set RUN_E2E=1 to also run Playwright E2E (requires Chromium or Chrome).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
PNPM="${PNPM:-pnpm}"
if ! command -v "$PNPM" >/dev/null 2>&1; then
  if [ -x "$ROOT/.tools/node_modules/.bin/pnpm" ]; then
    PNPM="$ROOT/.tools/node_modules/.bin/pnpm"
  else
    echo "error: pnpm not found. Install pnpm or set PNPM=/path/to/pnpm." >&2
    exit 1
  fi
fi

if [ ! -x "$PYTHON" ]; then
  echo "error: Python interpreter not found at $PYTHON (set PYTHON=/path/to/python)" >&2
  exit 1
fi

echo "==> Python lint (ruff)"
"$PYTHON" -m ruff check "$ROOT/server" "$ROOT/tests" "$ROOT/tools"

echo "==> Backend tests (pytest)"
(
  cd "$ROOT"
  PYTHONPATH="$ROOT/server" "$PYTHON" -m pytest -q
)

echo "==> Admin console: typecheck, unit tests, build"
(
  cd "$ROOT/frontend/admin"
  "$PNPM" run typecheck
  "$PNPM" test
  "$PNPM" run build
)

echo "==> Sync SDK: typecheck, unit + integration tests, build"
(
  cd "$ROOT/frontend/sync-sdk"
  "$PNPM" run typecheck
  "$PNPM" test
  "$PNPM" run build
)

echo "==> Refresh extension example vendor bundle"
mkdir -p "$ROOT/frontend/examples/single-extension/vendor"
cp "$ROOT/server/dataroost/web/sdk/dataroost-sync.esm.js" \
  "$ROOT/frontend/examples/single-extension/vendor/dataroost-sync.esm.js"

if [ "${RUN_E2E:-0}" = "1" ]; then
  echo "==> Playwright E2E (admin + single-HTML demo)"
  (
    cd "$ROOT/frontend/admin"
    "$PNPM" run test:e2e
  )
fi

echo "==> Release build + scan"
"$PYTHON" -B "$ROOT/tools/build_release.py"

echo "==> All checks passed"
