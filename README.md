# OpenDive v1.4.0 (Skydive Live Edition)

Open-source, cross-platform **Skydive-style Live Voice & Screen Desktop Assistant** by `valyriancipher` — runs on Windows, macOS, and Linux using your own API key (Gemini, OpenAI, OpenRouter) or local Ollama.

## What's New in v1.4.0
- **Authentic Skydive Light Glass Look:** Crisp frosted white-silver floating capsule (`Skydive Glass (Light)` default, with `Skydive Dark` optional in Settings) and matching light glass screen annotations.
- **Continuous Hands-Free Live Voice (Auto-VAD):** Click the blue orb once (or press `Ctrl+Space`) and talk naturally — OpenDive listens live, detects pauses automatically (~1.1s), executes or talks back aloud, remembers recent turns, and lets you steer mid-task or say `"stop"` anytime.
- **Fixed Global `Ctrl+Shift` Wake + Start with Windows:** Upgraded Windows focus forcing (`AttachThreadInput` + `SetWindowPos`) and clean `Ctrl+Shift` hold/tap detection (ignoring ghost lock keys and `Ctrl+Shift+<key>` shortcuts), plus an optional **Start with Windows** checkbox in Settings so `Ctrl+Shift` works right after boot.

## Quick Start
Download `OpenDive_by_Valyriancipher.exe` from **Releases**, or run from source:
```bash
pip install -r requirements.txt
python opendive.py
```
