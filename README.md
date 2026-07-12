# Living AI Companions

A local-first Linux desktop companion app featuring:

- **Luxion** — AI Dragon
- **Talon** — AI Tiger
- **Pip** — AI Penguin

Each creature floats on the desktop, breathes and gently moves, can be dragged around, opens a polished chat panel when clicked, remembers conversations locally, and talks to a local Ollama model.

## Install on Kali / Debian Linux

Open a terminal inside this folder and run:

```bash
chmod +x install.sh run.sh uninstall.sh
./install.sh
./run.sh
```

The installer creates a private Python virtual environment and a desktop launcher.

## Local AI chat

Install Ollama if it is not already present, then start it:

```bash
ollama serve
```

In a second terminal, make sure at least one supported model is available:

```bash
ollama list
ollama pull llama3.2
```

The default model is `llama3.2`. The app settings can select any model installed in Ollama, including a custom name typed into the model box.

## Controls

- **Left-click creature:** open or hide chat
- **Drag creature:** move it anywhere
- **Right-click creature:** controls and settings
- **Tray icon:** show/hide, chat, settings, change creature, quit
- **Enter:** send chat message
- **Shift+Enter:** new line

## Privacy

- Ollama requests go only to `127.0.0.1:11434`.
- Chat memory is stored at `~/.local/share/living-ai-companions/memory.sqlite3`.
- Settings are stored at `~/.config/living-ai-companions/settings.json`.
- The app does not require an account or API key.

## Optional voice

Install `espeak-ng`, then enable voice in Settings:

```bash
sudo apt install espeak-ng
```

## Current animation system

Version 1 uses polished concept-art creatures with procedural desktop animation: floating, breathing, gentle turning, thinking lights, and happy reactions. A later 3D-rigged version could add walking, facial blinking, limb movement, and screen-edge navigation.
