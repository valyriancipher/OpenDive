# OpenDive

An open-source, cross-platform desktop screen guide and assistant for **Windows, macOS, and Linux**—inspired by real-time desktop assistants, without platform lock-in or monthly subscriptions.

## Features
- **Guide Mode (Safe Overlay):** Sees your screen and draws a transparent highlight ring + callout label right over the button or menu you should click.
- **Act Mode (Desktop Control):** Clicks, types, presses hotkeys, and scrolls across your desktop apps with adjustable mouse speed (`Slow`, `Normal`, `Fast`).
- **Bring Your Own Model (Cloud or 100% Local):**
  - **Google Gemini API** (free tier via Google AI Studio — default `gemini-2.5-flash`)
  - **OpenAI API** (`gpt-4o-mini` / `gpt-4o`)
  - **Ollama (100% Offline Local)** (`qwen2.5vl:7b`, `llama3.2-vision`)
  - **OpenRouter / LM Studio** (any OpenAI-compatible vision endpoint)
- **Built-in Safety:** Instant **Stop** button, **double-Escape** emergency halt, and top-left corner mouse failsafe.
- **Clean Native Interface:** Slim always-on-top toolbar with expandable log—no bloat.

## Run from Source
```bash
pip install -r requirements.txt
python opendive.py
```

## Windows Executable
Download `OpenDive_by_Valyriancipher.exe` from the **Releases** tab.

## License
MIT
