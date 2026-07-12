#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
DESKTOP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$DESKTOP_DIR/living-ai-companions.desktop"

printf '\n=== Living AI Companions Installer ===\n\n'

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is required. On Kali/Debian run:"
  echo "  sudo apt update && sudo apt install python3 python3-venv"
  exit 1
fi

if ! python3 -m venv --help >/dev/null 2>&1; then
  echo "The Python venv module is missing. Install it with:"
  echo "  sudo apt update && sudo apt install python3-venv"
  exit 1
fi

python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --upgrade pip wheel
"$VENV/bin/python" -m pip install --upgrade PyQt6

mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Living AI Companions
Comment=Dragon, tiger and penguin local AI desktop companions
Exec=$ROOT/run.sh
Icon=$ROOT/assets/penguin_icon.png
Terminal=false
Categories=Utility;Education;
StartupNotify=true
EOF
chmod +x "$DESKTOP_FILE" "$ROOT/run.sh" "$ROOT/install.sh"

printf '\nInstallation complete.\n'
printf 'Start it now with:\n  %s/run.sh\n\n' "$ROOT"
printf 'For AI chat, make sure Ollama is running:\n  ollama serve\n\n'
