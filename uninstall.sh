#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
rm -f "$HOME/.local/share/applications/living-ai-companions.desktop"
rm -f "$HOME/.config/autostart/living-ai-companions.desktop"
echo "Launcher and autostart entry removed."
echo "The project folder and local memories were not deleted."
echo "Memory location: $HOME/.local/share/living-ai-companions"
echo "To remove the app completely, delete: $ROOT"
