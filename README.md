# OpenDive

An open-source, cross-platform **voice and screen** desktop assistant for **Windows, macOS, and Linux**—without platform lock-in or monthly subscriptions.

## Features
- **Voice Control (`Speak` button / `Ctrl+Space`):** Speak commands naturally in English, Hindi, or Hinglish—OpenDive transcribes your voice directly via Gemini and runs the command hands-free.
- **Guide Mode (Safe Overlay):** Sees your screen and draws a transparent highlight ring + callout label right over the button or menu you should click.
- **Act Mode (Desktop Control):** Opens URLs, clicks, types, presses hotkeys, and scrolls across your desktop apps with adjustable mouse speed (`Slow`, `Normal`, `Fast`).
- **Auto-Detect Active Models:** Uses `gemini-3.5-flash-lite` by default, includes a live **Detect Models** button in Settings, and automatically falls back if a model ID is retired.
- **Bring Your Own Model:** Supports Google Gemini (AI Studio), OpenAI, local Ollama vision models, and OpenRouter/LM Studio.
- **Built-in Safety:** Instant **Stop** button, **double-Escape** emergency halt, and top-left corner mouse failsafe.

## Run from Source
```bash
pip install -r requirements.txt
python opendive.py
```

## Windows Executable
Download `OpenDive_by_Valyriancipher.exe` from the **Releases** tab.

## License
MIT
