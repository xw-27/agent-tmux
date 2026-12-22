#!/usr/bin/env bash
# Fetch tmux 3.8a, apply the overview patch and build it.
#
# Usage: scripts/build-tmux.sh [workdir] [jobs]
#   workdir  where to keep the source tree (default: .build/tmux-3.8a)
#   jobs     parallel make jobs (default: nproc)
set -euo pipefail

DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." >/dev/null 2>&1 && pwd)"
WORKDIR="${1:-$DIR/.build/tmux-3.8a}"
JOBS="${2:-$(nproc 2>/dev/null || echo 2)}"
PATCH="$DIR/patches/tmux-3.8a-overview.patch"
BASE_TAG="3.8a"

if [ ! -f "$PATCH" ]; then
  echo "patch not found: $PATCH" >&2
  exit 1
fi

if [ ! -d "$WORKDIR/.git" ]; then
  mkdir -p "$(dirname "$WORKDIR")"
  git clone --branch "$BASE_TAG" --depth 1 \
    https://github.com/tmux/tmux.git "$WORKDIR"
fi

cd "$WORKDIR"
git checkout -q "$BASE_TAG" 2>/dev/null || true

if git apply --reverse --check "$PATCH" >/dev/null 2>&1; then
  echo "patch already applied in $WORKDIR"
else
  git apply "$PATCH"
  echo "applied $PATCH"
fi

if [ ! -f configure ]; then
  sh autogen.sh
fi
if [ ! -f Makefile ]; then
  ./configure
fi
make -j"$JOBS"

echo "$WORKDIR/tmux"
