# OpenDive v1.2.1

Open-source, cross-platform **Voice & Screen Desktop Assistant** by `valyriancipher` — runs on Windows, macOS, and Linux with your own API key (Gemini, OpenAI, OpenRouter) or a 100% local Ollama vision model.

## What's New in v1.2.1
- **Global `Ctrl+Shift` Wake Hotkey:** Press `Ctrl+Shift` from any app (even when minimized) to instantly activate and focus OpenDive (ignores `Ctrl+Shift+<key>` shortcuts like `Ctrl+Shift+T`).
- **Futuristic Floating HUD:** Translucent obsidian-and-cyan frameless command bar you can drag anywhere, with a live pulsing status orb and active model pill.
- **Voice-First Controls (`Ctrl+Space`):** Click **● SPEAK** (or press `Ctrl+Space`) with an animated live voice waveform — supports **Gemini native audio** (English/Hindi/Hinglish) and **OpenAI Whisper**.
- **One-Click Quick Actions:** Launch YouTube, Google, Notepad, or explain your screen with a single click.
- **HUD Targeting Reticle (Guide Mode):** Draws a sci-fi crosshair reticle and callout badge right on your screen without taking over your mouse.
- **Safety First:** Dedicated coral-red **STOP** button, double-Escape kill switch, and local-only API key storage.

## Quick Start
Download `OpenDive_by_Valyriancipher.exe` from **Releases**, or run from source:
```bash
pip install -r requirements.txt
python opendive.py
```
