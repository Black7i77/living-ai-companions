#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"

if [[ ! -x "$VENV/bin/python" ]]; then
  echo "Living AI Companions is not installed yet."
  echo "Run:  $ROOT/install.sh"
  exit 1
fi

exec "$VENV/bin/python" "$ROOT/main.py" "$@"
