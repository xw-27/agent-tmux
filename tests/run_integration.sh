#!/usr/bin/env bash
# Run the real tmux end-to-end suite against a patched tmux binary.
#
#   scripts/build-tmux.sh          # fetch 3.8a + apply patch + build
#   tests/run_integration.sh       # uses .build/tmux-3.8a/tmux by default
#
# Set TMUX_BIN to test another patched build.  The suite needs Python's
# third-party `pyte` package (pip install pyte) to emulate the terminal.
#
# On systems/containers without /dev/ptmx (or with no devpts mounted) this
# re-executes itself inside a private user+mount namespace with its own
# devpts instance, so tmux can allocate PTYs without touching the host.
set -euo pipefail

DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." >/dev/null 2>&1 && pwd)"
PY="${PYTHON:-python3}"
TMUX_BIN="${TMUX_BIN:-$DIR/.build/tmux-3.8a/tmux}"

if [ ! -x "$TMUX_BIN" ]; then
  echo "patched tmux binary not found: $TMUX_BIN" >&2
  echo "run scripts/build-tmux.sh first, or set TMUX_BIN" >&2
  exit 2
fi

if ! "$PY" -c 'import pyte' >/dev/null 2>&1; then
  echo "python package 'pyte' is required for integration tests (pip install pyte)" >&2
  exit 2
fi

export TMUX_BIN

if [ -e /dev/ptmx ]; then
  cd "$DIR"
  PYTHONPATH="$DIR/tests${PYTHONPATH:+:$PYTHONPATH}" exec "$PY" -m unittest "${@:-test_integration}" -v
fi

if ! command -v unshare >/dev/null 2>&1; then
  echo "no /dev/ptmx and no unshare; cannot allocate PTYs for integration tests" >&2
  exit 2
fi

exec unshare -rmpf bash -c '
  set -euo pipefail
  DIR="$1"; PY="$2"; shift 2
  mkdir -p /dev/pts
  mount -t devpts -o newinstance,ptmxmode=0666,mode=0620 devpts /dev/pts 2>/dev/null || true
  mount -t proc proc /proc 2>/dev/null || true
  ln -sf /dev/pts/ptmx /dev/ptmx
  cd "$DIR"
  export PYTHONPATH="$DIR/tests${PYTHONPATH:+:$PYTHONPATH}"
  exec "$PY" -m unittest "${@:-test_integration}" -v
' bash "$DIR" "$PY" "$@"
