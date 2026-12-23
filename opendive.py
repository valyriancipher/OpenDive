"""OpenDive — Open-Source Cross-Platform Voice & Screen Desktop Assistant.

Runs on Windows, macOS, and Linux using your own API key (Gemini, OpenAI,
OpenRouter) or a 100% local Ollama vision model. Supports Voice Control
(speak commands in English/Hindi/Hinglish), Guide Mode (on-screen highlight
overlay), and Act Mode (mouse/keyboard/URL control) with instant Stop and
double-Escape kill switch.
"""

from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import wave
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageGrab

APP_NAME = "OpenDive"
APP_VERSION = "1.1.0"
CONFIG_PATH = Path.home() / ".opendive_config.json"

DEPRECATED_GEMINI_MAP = {
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-3.8-flash",
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
}

PROVIDERS = {
    "Gemini (Google AI Studio)": {
        "default_model": "gemini-3.5-flash-lite",
        "models": ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.1-flash-lite"],
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
    },
    "OpenAI": {
        "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o"],
        "base_url": "https://api.openai.com/v1",
    },
    "Ollama (Local / Offline)": {
        "default_model": "qwen2.5vl:7b",
        "models": ["qwen2.5vl:7b", "llama3.2-vision", "llava"],
        "base_url": "http://localhost:11434",
    },
    "OpenAI-Compatible (OpenRouter / LM Studio)": {
        "default_model": "openai/gpt-4o-mini",
        "models": ["openai/gpt-4o-mini", "google/gemini-3.5-flash-lite"],
        "base_url": "https://openrouter.ai/api/v1",
    },
}

SPEED_DURATIONS = {
    "Slow (Easy to follow)": 0.55,
    "Normal": 0.25,
    "Fast": 0.08,
}


def load_config(path: Path = CONFIG_PATH) -> dict:
    defaults = {
        "provider": "Gemini (Google AI Studio)",
        "api_key": "",
        "model": "gemini-3.5-flash-lite",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "mouse_speed": "Normal",
        "max_steps": 15,
        "voice_auto_run": True,
        "speak_replies": False,
    }
    if not path.exists():
        return defaults
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            defaults.update(saved)
    except (OSError, json.JSONDecodeError):
        pass

    # Auto-migrate retired Gemini 2.x model IDs
    if defaults.get("provider", "").startswith("Gemini"):
        old_m = defaults.get("model", "")
        if old_m in DEPRECATED_GEMINI_MAP:
            defaults["model"] = DEPRECATED_GEMINI_MAP[old_m]
            try:
                save_config(defaults, path)
            except OSError:
                pass
    return defaults


def save_config(cfg: dict, path: Path = CONFIG_PATH) -> None:
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def list_gemini_models(api_key: str, base_url: str = "https://generativelanguage.googleapis.com/v1beta") -> list[str]:
    """Fetch active generateContent Gemini models available for this API key."""
    url = f"{base_url.rstrip('/')}/models?key={api_key}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    models: list[str] = []
    for item in data.get("models", []):
        methods = item.get("supportedGenerationMethods", [])
        name = item.get("name", "").replace("models/", "")
        if "generateContent" in methods and "gemini" in name and "tts" not in name and "image" not in name and "embedding" not in name:
            models.append(name)
    # Prefer Flash / Flash-Lite models first
    models.sort(key=lambda m: (0 if "flash" in m else 1, m), reverse=False)
    return models


def norm_to_screen(x_norm: float, y_norm: float, width: int, height: int) -> tuple[int, int]:
    x = max(0, min(width - 1, int(round((float(x_norm) / 1000.0) * width))))
    y = max(0, min(height - 1, int(round((float(y_norm) / 1000.0) * height))))
    return x, y


def parse_action_json(raw_text: str) -> dict:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start:end + 1]
    obj = json.loads(text)
    if not isinstance(obj, dict) or "action" not in obj:
        raise ValueError("Model response missing 'action' field.")
    return obj


def build_system_prompt(mode: str, width: int, height: int) -> str:
    if mode == "guide":
        return (
            f"You are OpenDive, a desktop guide looking at a {width}x{height} screenshot.\n"
            "Do NOT execute clicks. Instead, show the user exactly where to click or what to do.\n"
            "Use normalized coordinates where x=0 is left, x=1000 is right, y=0 is top, y=1000 is bottom.\n"
            "Respond with ONLY a single JSON object:\n"
            '{"action": "annotate", "x": 500, "y": 300, "label": "Short instruction here", "message": "Brief explanation"}\n'
            "If no on-screen target applies, return:\n"
            '{"action": "done", "message": "Clear answer for the user"}'
        )
    return (
        f"You are OpenDive, a careful desktop assistant controlling a {width}x{height} screen.\n"
        "Use normalized coordinates where x=0 is left, x=1000 is right, y=0 is top, y=1000 is bottom.\n"
        "Choose ONE next action and respond with ONLY a single JSON object using one of these schemas:\n"
        '- {"action": "open_url", "url": "https://www.youtube.com", "note": "Opening YouTube in browser"}\n'
        '- {"action": "click", "x": 500, "y": 300, "button": "left", "clicks": 1, "note": "why"}\n'
        '- {"action": "type", "text": "hello", "press_enter": true, "note": "why"}\n'
        '- {"action": "hotkey", "keys": ["ctrl", "t"], "note": "why"}\n'
        '- {"action": "press_key", "key": "enter", "note": "why"}\n'
        '- {"action": "scroll", "amount": -400, "note": "why"}\n'
        '- {"action": "wait", "seconds": 1.0, "note": "why"}\n'
        '- {"action": "annotate", "x": 500, "y": 300, "label": "Look here", "note": "why"}\n'
        '- {"action": "done", "message": "Summary of what was completed"}\n'
        "Prefer open_url when the user asks to open a website. Never delete files or make payments."
    )


def encode_screenshot_jpeg(img: Image.Image, max_dim: int = 1280) -> str:
    work = img.convert("RGB")
    if max(work.width, work.height) > max_dim:
        work.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=78)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def transcribe_voice_command(cfg: dict, wav_bytes: bytes) -> str:
    """Transcribe spoken command WAV bytes using Gemini native audio (or OpenAI Whisper)."""
    provider = cfg.get("provider", "")
    api_key = cfg.get("api_key", "").strip()
    base_url = cfg.get("base_url", "").strip().rstrip("/")
    model = cfg.get("model", "").strip()

    if provider.startswith("Gemini"):
        if not api_key:
            raise RuntimeError("Enter your Gemini API key in Settings first.")
        b64 = base64.b64encode(wav_bytes).decode("ascii")
        url = f"{base_url}/models/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": "Transcribe this spoken computer command verbatim as a single plain-text sentence (no quotes, no commentary)."},
                    {"inline_data": {"mime_type": "audio/wav", "data": b64}},
                ],
            }],
            "generationConfig": {"temperature": 0.0},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()

    raise RuntimeError("Built-in voice transcription currently uses Gemini (select Gemini in Settings).")


def speak_text_async(text: str) -> None:
    """Speak short status text via Windows built-in SAPI TTS (zero dependencies)."""
    if not sys.platform.startswith("win") or not text:
        return
    safe = text.replace("'", " ").replace('"', " ")[:180]
    cmd = [
        "powershell", "-NoProfile", "-Command",
        f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe}')"
    ]
    threading.Thread(
        target=lambda: subprocess.run(cmd, creationflags=0x08000000, capture_output=True),
        daemon=True,
    ).start()


def call_vision_model(cfg: dict, system_prompt: str, user_prompt: str, img_b64: str) -> dict:
    provider = cfg.get("provider", "")
    model = cfg.get("model", "").strip()
    api_key = cfg.get("api_key", "").strip()
    base_url = cfg.get("base_url", "").strip().rstrip("/")

    if provider.startswith("Gemini"):
        if not api_key:
            raise RuntimeError("Enter your Gemini API key in Settings first.")

        def _invoke(target_model: str) -> dict:
            url = f"{base_url}/models/{target_model}:generateContent?key={api_key}"
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{
                    "role": "user",
                    "parts": [
                        {"text": user_prompt},
                        {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                    ],
                }],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return parse_action_json(text)

        try:
            return _invoke(model)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                # Auto-discover an active Flash model and retry once
                avail = list_gemini_models(api_key, base_url)
                if avail:
                    fallback = avail[0]
                    cfg["model"] = fallback
                    save_config(cfg)
                    return _invoke(fallback)
            raise

    if provider.startswith("Ollama"):
        url = f"{base_url}/api/chat"
        payload = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt, "images": [img_b64]},
            ],
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return parse_action_json(data["message"]["content"])

    if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
        raise RuntimeError("Enter your API key in Settings first.")
    url = f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
                ],
            },
        ],
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return parse_action_json(data["choices"][0]["message"]["content"])


class ScreenOverlay:
    CHROMA = "#ff00ff"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.win: tk.Toplevel | None = None

    def show_annotation(self, x: int, y: int, label: str) -> None:
        self.clear()
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        w = self.root.winfo_screenwidth()
        h = self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+0+0")

        if sys.platform.startswith("win"):
            win.configure(bg=self.CHROMA)
            win.attributes("-transparentcolor", self.CHROMA)
            canvas_bg = self.CHROMA
        else:
            win.attributes("-alpha", 0.35)
            canvas_bg = "#111827"

        canvas = tk.Canvas(win, width=w, height=h, bg=canvas_bg, highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        r = 26
        canvas.create_oval(x - r, y - r, x + r, y + r, outline="#0067c0", width=4)
        canvas.create_oval(x - 6, y - 6, x + 6, y + 6, fill="#0067c0", outline="#ffffff", width=2)

        bx = min(w - 280, max(16, x + 34))
        by = max(16, y - 20)
        txt_id = canvas.create_text(bx + 10, by + 10, text=label, anchor="nw", fill="#111827", font=("Segoe UI", 10, "bold"), width=240)
        bbox = canvas.bbox(txt_id)
        if bbox:
            pad = 8
            rect_id = canvas.create_rectangle(
                bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad,
                fill="#ffffff", outline="#0067c0", width=2
            )
            canvas.tag_raise(txt_id, rect_id)

        canvas.bind("<Button-1>", lambda _e: self.clear())
        self.win = win

    def clear(self) -> None:
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None


class OpenDiveApp:
    BG = "#f3f3f3"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.geometry("720x168")
        self.root.minsize(600, 155)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=self.BG)

        self.cfg = load_config()
        self.overlay = ScreenOverlay(root)
        self.running = False
        self.listening = False
        self.audio_chunks: list[bytes] = []
        self.audio_stream = None
        self.stop_event = threading.Event()
        self.last_esc_time = 0.0
        self.log_visible = False

        self._build_ui()
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Control-space>", lambda _e: self._toggle_voice())

    def _build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            style.theme_use("clam")

        top = ttk.Frame(self.root, padding=(10, 10, 10, 6))
        top.pack(fill="x")

        self.voice_btn = ttk.Button(top, text="Speak", command=self._toggle_voice, width=10)
        self.voice_btn.pack(side="left", padx=(0, 6))

        self.prompt_var = tk.StringVar()
        self.prompt_entry = ttk.Entry(top, textvariable=self.prompt_var, font=("Segoe UI", 10))
        self.prompt_entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.prompt_entry.bind("<Return>", lambda _e: self._start_task())

        self.run_btn = ttk.Button(top, text="Run", command=self._start_task)
        self.run_btn.pack(side="left", padx=(6, 0))
        self.stop_btn = ttk.Button(top, text="Stop", command=self._stop_task, state="disabled")
        self.stop_btn.pack(side="left", padx=(4, 0))

        ctrl = ttk.Frame(self.root, padding=(10, 2, 10, 6))
        ctrl.pack(fill="x")

        ttk.Label(ctrl, text="Mode:").pack(side="left")
        self.mode_var = tk.StringVar(value="act")
        ttk.Radiobutton(ctrl, text="Guide (Highlight)", variable=self.mode_var, value="guide").pack(side="left", padx=(4, 8))
        ttk.Radiobutton(ctrl, text="Act (Control PC)", variable=self.mode_var, value="act").pack(side="left")

        ttk.Button(ctrl, text="Clear Overlay", command=self.overlay.clear).pack(side="right")
        ttk.Button(ctrl, text="Log", command=self._toggle_log).pack(side="right", padx=4)
        ttk.Button(ctrl, text="Settings...", command=self._open_settings).pack(side="right")

        self.log_frame = ttk.Frame(self.root, padding=(10, 0, 10, 6))
        self.log_box = tk.Text(self.log_frame, height=9, bg="#ffffff", fg="#111827", relief="solid", borderwidth=1, font=("Consolas", 9), state="disabled")
        self.log_box.pack(fill="both", expand=True)

        self.status_var = tk.StringVar(value=f"Ready ({self.cfg['model']}) — Click 'Speak' (Ctrl+Space) or type a command. Esc x2 = Stop.")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken", anchor="w", padding=(10, 3)).pack(fill="x", side="bottom")

    def _toggle_log(self) -> None:
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.log_frame.pack(fill="both", expand=True)
            self.root.geometry("720x360")
        else:
            self.log_frame.pack_forget()
            self.root.geometry("720x168")

    def _log(self, msg: str) -> None:
        def append() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"{msg}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            self.status_var.set(msg[:115])
        self.root.after(0, append)

    def _on_escape(self, _event) -> None:
        now = time.time()
        if now - self.last_esc_time <= 1.0:
            self._stop_task()
        self.last_esc_time = now

    def _stop_task(self) -> None:
        self.stop_event.set()
        if self.listening:
            self._finish_voice_recording(auto_run=False)
        self.overlay.clear()
        self._log("Stopped by user.")

    # Voice Control (sounddevice + Gemini Native Audio)
    def _toggle_voice(self) -> None:
        if self.running:
            return
        if self.listening:
            self._finish_voice_recording(auto_run=bool(self.cfg.get("voice_auto_run", True)))
            return
        try:
            import sounddevice as sd
        except ImportError:
            messagebox.showwarning(
                APP_NAME,
                "Microphone capture requires sounddevice.\n\nRun: pip install sounddevice",
            )
            return

        self.audio_chunks = []
        self.listening = True
        self.voice_btn.configure(text="Stop Mic")
        self._log("Listening... Speak your command, then click 'Stop Mic'.")

        def callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
            self.audio_chunks.append(bytes(indata))

        try:
            self.audio_stream = sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", callback=callback)
            self.audio_stream.start()
        except Exception as exc:
            self.listening = False
            self.voice_btn.configure(text="Speak")
            messagebox.showerror(APP_NAME, f"Microphone error: {exc}")

    def _finish_voice_recording(self, auto_run: bool) -> None:
        self.listening = False
        self.voice_btn.configure(text="Speak")
        if self.audio_stream is not None:
            try:
                self.audio_stream.stop()
                self.audio_stream.close()
            except Exception:
                pass
            self.audio_stream = None

        raw_pcm = b"".join(self.audio_chunks)
        self.audio_chunks = []
        if len(raw_pcm) < 3200:
            self._log("Recording too short — click 'Speak' and try again.")
            return

        self._log("Understanding your voice command...")
        wav_bytes = pcm16_to_wav_bytes(raw_pcm, 16000)

        def worker() -> None:
            try:
                transcript = transcribe_voice_command(self.cfg, wav_bytes)
                if not transcript:
                    self._log("Could not hear a command. Try speaking closer to the mic.")
                    return

                def apply() -> None:
                    self.prompt_var.set(transcript)
                    self._log(f"Heard: {transcript}")
                    if auto_run:
                        self._start_task()

                self.root.after(0, apply)
            except Exception as exc:
                self._log(f"Voice error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _start_task(self) -> None:
        if self.running:
            return
        goal = self.prompt_var.get().strip()
        if not goal:
            messagebox.showinfo(APP_NAME, "Click 'Speak' or type what you want OpenDive to do.")
            return
        self.stop_event.clear()
        self.running = True
        self.run_btn.configure(state="disabled")
        self.voice_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.overlay.clear()

        threading.Thread(target=self._run_loop, args=(goal, self.mode_var.get()), daemon=True).start()

    def _run_loop(self, goal: str, mode: str) -> None:
        history: list[str] = []
        max_steps = 1 if mode == "guide" else int(self.cfg.get("max_steps", 15))
        duration = SPEED_DURATIONS.get(self.cfg.get("mouse_speed", "Normal"), 0.25)

        try:
            for step in range(1, max_steps + 1):
                if self.stop_event.is_set():
                    break
                self._log(f"Step {step}: Reading screen ({self.cfg['model']})...")
                self.root.after(0, self.root.withdraw)
                time.sleep(0.18)
                shot = ImageGrab.grab()
                self.root.after(0, self.root.deiconify)

                w, h = shot.size
                img_b64 = encode_screenshot_jpeg(shot)
                sys_prompt = build_system_prompt(mode, w, h)
                user_prompt = f"User request: {goal}\nPrevious steps:\n" + ("\n".join(history[-6:]) or "None")

                action_obj = call_vision_model(self.cfg, sys_prompt, user_prompt, img_b64)
                act = str(action_obj.get("action", "")).lower()
                note = action_obj.get("note") or action_obj.get("message") or action_obj.get("label") or act

                if self.stop_event.is_set():
                    break

                if act == "done":
                    msg = str(action_obj.get("message", "Task finished."))
                    self._log(f"Done: {msg}")
                    if self.cfg.get("speak_replies"):
                        speak_text_async(msg)
                    break

                if act == "annotate":
                    px, py = norm_to_screen(action_obj.get("x", 500), action_obj.get("y", 500), w, h)
                    label = str(action_obj.get("label") or note)
                    self.root.after(0, lambda x=px, y=py, l=label: self.overlay.show_annotation(x, y, l))
                    self._log(f"Highlight at ({px}, {py}): {label}")
                    if self.cfg.get("speak_replies"):
                        speak_text_async(label)
                    if mode == "guide":
                        break
                    history.append(f"Step {step}: annotated ({px},{py})")
                    continue

                if mode != "act":
                    self._log(f"Guide: {note}")
                    break

                import pyautogui
                pyautogui.FAILSAFE = True

                if act == "open_url":
                    url = str(action_obj.get("url", "")).strip()
                    if url.startswith(("http://", "https://")):
                        self._log(f"Step {step}: Opening {url}")
                        webbrowser.open(url)
                        time.sleep(1.5)
                elif act == "click":
                    px, py = norm_to_screen(action_obj.get("x", 500), action_obj.get("y", 500), w, h)
                    btn = str(action_obj.get("button", "left"))
                    clicks = int(action_obj.get("clicks", 1))
                    self._log(f"Step {step}: Click ({px}, {py}) — {note}")
                    pyautogui.moveTo(px, py, duration=duration)
                    pyautogui.click(x=px, y=py, clicks=clicks, button=btn)
                elif act == "type":
                    txt = str(action_obj.get("text", ""))
                    self._log(f"Step {step}: Type '{txt[:35]}' — {note}")
                    pyautogui.write(txt, interval=0.02)
                    if action_obj.get("press_enter"):
                        pyautogui.press("enter")
                elif act == "press_key":
                    key = str(action_obj.get("key", "")).lower()
                    if key:
                        self._log(f"Step {step}: Key '{key}' — {note}")
                        pyautogui.press(key)
                elif act == "hotkey":
                    keys = [str(k).lower() for k in action_obj.get("keys", [])]
                    if keys:
                        self._log(f"Step {step}: Hotkey {'+'.join(keys)} — {note}")
                        pyautogui.hotkey(*keys)
                elif act == "scroll":
                    amt = int(action_obj.get("amount", -300))
                    self._log(f"Step {step}: Scroll {amt} — {note}")
                    pyautogui.scroll(amt)
                elif act == "wait":
                    secs = min(5.0, max(0.2, float(action_obj.get("seconds", 1.0))))
                    self._log(f"Step {step}: Waiting {secs:.1f}s...")
                    time.sleep(secs)
                else:
                    self._log(f"Unknown action '{act}', stopping.")
                    break

                history.append(f"Step {step}: {act} ({note})")
                time.sleep(0.5)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:260]
            self._log(f"API HTTP {exc.code}: {body}")
        except Exception as exc:
            self._log(f"Error: {exc}")
        finally:
            def finish() -> None:
                self.running = False
                self.run_btn.configure(state="normal")
                self.voice_btn.configure(state="normal")
                self.stop_btn.configure(state="disabled")
            self.root.after(0, finish)

    def _open_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} Settings")
        win.geometry("480x390")
        win.attributes("-topmost", True)
        win.configure(bg=self.BG)

        pad = {"padx": 12, "pady": 4}
        prov_var = tk.StringVar(value=self.cfg["provider"])
        key_var = tk.StringVar(value=self.cfg["api_key"])
        model_var = tk.StringVar(value=self.cfg["model"])
        url_var = tk.StringVar(value=self.cfg["base_url"])
        speed_var = tk.StringVar(value=self.cfg["mouse_speed"])
        auto_run_var = tk.BooleanVar(value=bool(self.cfg.get("voice_auto_run", True)))
        speak_var = tk.BooleanVar(value=bool(self.cfg.get("speak_replies", False)))

        ttk.Label(win, text="AI Provider:").pack(anchor="w", **pad)
        cb = ttk.Combobox(win, textvariable=prov_var, values=list(PROVIDERS.keys()), state="readonly")
        cb.pack(fill="x", padx=12)

        ttk.Label(win, text="API Key (stored locally; leave blank for Ollama):").pack(anchor="w", **pad)
        ttk.Entry(win, textvariable=key_var, show="*").pack(fill="x", padx=12)

        ttk.Label(win, text="Model Name:").pack(anchor="w", **pad)
        mrow = ttk.Frame(win)
        mrow.pack(fill="x", padx=12)
        model_cb = ttk.Combobox(mrow, textvariable=model_var, values=PROVIDERS.get(prov_var.get(), {}).get("models", []))
        model_cb.pack(side="left", fill="x", expand=True)

        def detect_models() -> None:
            k = key_var.get().strip()
            if not k:
                messagebox.showinfo(APP_NAME, "Paste your Gemini API key first.", parent=win)
                return
            try:
                found = list_gemini_models(k, url_var.get().strip())
                if found:
                    model_cb.configure(values=found)
                    model_var.set(found[0])
                    messagebox.showinfo(APP_NAME, f"Found {len(found)} active models. Selected: {found[0]}", parent=win)
                else:
                    messagebox.showwarning(APP_NAME, "No active Gemini models returned for this key.", parent=win)
            except Exception as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=win)

        ttk.Button(mrow, text="Detect Models", command=detect_models).pack(side="left", padx=(6, 0))

        def on_prov_change(_e=None) -> None:
            info = PROVIDERS.get(prov_var.get())
            if info:
                model_cb.configure(values=info["models"])
                model_var.set(info["default_model"])
                url_var.set(info["base_url"])

        cb.bind("<<ComboboxSelected>>", on_prov_change)

        ttk.Label(win, text="Base URL:").pack(anchor="w", **pad)
        ttk.Entry(win, textvariable=url_var).pack(fill="x", padx=12)

        ttk.Label(win, text="Mouse Speed (Act Mode):").pack(anchor="w", **pad)
        ttk.Combobox(win, textvariable=speed_var, values=list(SPEED_DURATIONS.keys()), state="readonly").pack(fill="x", padx=12)

        ttk.Checkbutton(win, text="Auto-run immediately after speaking", variable=auto_run_var).pack(anchor="w", padx=12, pady=(8, 2))
        ttk.Checkbutton(win, text="Speak replies aloud (Windows TTS)", variable=speak_var).pack(anchor="w", padx=12, pady=2)

        def save() -> None:
            self.cfg.update({
                "provider": prov_var.get(),
                "api_key": key_var.get().strip(),
                "model": model_var.get().strip(),
                "base_url": url_var.get().strip(),
                "mouse_speed": speed_var.get(),
                "voice_auto_run": auto_run_var.get(),
                "speak_replies": speak_var.get(),
            })
            save_config(self.cfg)
            self.status_var.set(f"Saved ({self.cfg['model']})")
            win.destroy()

        btns = ttk.Frame(win, padding=12)
        btns.pack(fill="x")
        ttk.Button(btns, text="Save", command=save).pack(side="right")
        ttk.Button(btns, text="Cancel", command=win.destroy).pack(side="right", padx=6)


def main() -> None:
    root = tk.Tk()
    OpenDiveApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
