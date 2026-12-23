"""OpenDive — Open-Source Cross-Platform Futuristic Voice & Screen Desktop Assistant.

Runs on Windows, macOS, and Linux using your own API key (Gemini, OpenAI,
OpenRouter) or a 100% local Ollama vision model. Features a sleek dark-glass
floating HUD, live voice waveform (English/Hindi/Hinglish), Guide Mode
(futuristic HUD targeting overlay), and Act Mode (mouse/keyboard/URL control)
with instant Stop and double-Escape kill switch.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import math
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import uuid
import wave
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageGrab

APP_NAME = "OpenDive"
APP_VERSION = "1.2.1"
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

# Futuristic Obsidian HUD Theme
THEME = {
    "bg": "#0B101D",
    "surface": "#121A2D",
    "surface_hover": "#1A2540",
    "input_bg": "#0F172A",
    "border": "#1E2D4A",
    "accent": "#00E5FF",
    "accent_dim": "#0891B2",
    "accent_bg": "#0B2938",
    "violet": "#8B5CF6",
    "danger": "#F43F5E",
    "danger_bg": "#3B1220",
    "success": "#10B981",
    "text": "#F1F5F9",
    "text_muted": "#94A3B8",
    "placeholder": "#64748B",
}

QUICK_ACTIONS = [
    ("YouTube", "Open YouTube in my browser"),
    ("Google", "Open Google in my browser"),
    ("Notepad", "Open Notepad"),
    ("Explain Screen", "Explain what is currently on my screen"),
]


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


def _build_multipart_wav(wav_bytes: bytes, model: str = "whisper-1") -> tuple[bytes, str]:
    boundary = f"----OpenDiveBoundary{uuid.uuid4().hex}"
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model}\r\n".encode("utf-8"),
        (
            f"--{boundary}\r\n"
            "Content-Disposition: form-data; name=\"file\"; filename=\"command.wav\"\r\n"
            "Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + wav_bytes + b"\r\n",
        f"--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def transcribe_voice_command(cfg: dict, wav_bytes: bytes) -> str:
    """Transcribe spoken command WAV bytes using Gemini native audio or OpenAI Whisper."""
    provider = cfg.get("provider", "")
    api_key = cfg.get("api_key", "").strip()
    base_url = cfg.get("base_url", "").strip().rstrip("/")
    model = cfg.get("model", "").strip()

    if provider.startswith("Gemini"):
        if not api_key:
            raise RuntimeError("Enter your Gemini API key in Settings first.")
        b64 = base64.b64encode(wav_bytes).decode("ascii")

        def _invoke(target_model: str) -> str:
            url = f"{base_url}/models/{target_model}:generateContent?key={api_key}"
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

        try:
            return _invoke(model)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                avail = list_gemini_models(api_key, base_url)
                if avail:
                    fallback = avail[0]
                    cfg["model"] = fallback
                    save_config(cfg)
                    return _invoke(fallback)
            raise

    if provider == "OpenAI":
        if not api_key:
            raise RuntimeError("Enter your OpenAI API key in Settings first.")
        body, content_type = _build_multipart_wav(wav_bytes, "whisper-1")
        url = f"{base_url}/audio/transcriptions"
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": content_type},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("text", "")).strip()

    raise RuntimeError("Voice transcription supports Gemini or OpenAI (select either in Settings).")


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



MODIFIER_VKS = {0x10, 0x11, 0xA0, 0xA1, 0xA2, 0xA3}  # Shift / Ctrl (generic + L/R)


class GlobalCtrlShiftListener:
    """Zero-dependency Windows global Ctrl+Shift tap detector (ignores Ctrl+Shift+<key> shortcuts)."""

    def __init__(self, on_trigger, key_state_fn=None, poll_interval: float = 0.035) -> None:
        self.on_trigger = on_trigger
        self.poll_interval = poll_interval
        self._stop = threading.Event()
        self._armed = False
        self._cancelled = False
        if key_state_fn is not None:
            self._is_down = key_state_fn
        elif sys.platform.startswith("win"):
            user32 = ctypes.windll.user32
            self._is_down = lambda vk: bool(user32.GetAsyncKeyState(vk) & 0x8000)
        else:
            self._is_down = None

    def step(self) -> bool:
        """Run one poll tick. Returns True if Ctrl+Shift tap fired."""
        if self._is_down is None:
            return False
        ctrl = self._is_down(0x11)
        shift = self._is_down(0x10)
        if ctrl and shift:
            self._armed = True
            if not self._cancelled:
                for vk in range(0x08, 0xFE):
                    if vk not in MODIFIER_VKS and self._is_down(vk):
                        self._cancelled = True
                        break
            return False

        if self._armed:
            should_fire = not self._cancelled
            self._armed = False
            self._cancelled = False
            if should_fire:
                self.on_trigger()
                return True
        return False

    def start(self) -> None:
        if self._is_down is None:
            return
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:
                pass
            time.sleep(self.poll_interval)

    def stop(self) -> None:
        self._stop.set()


class ScreenOverlay:
    """Futuristic HUD targeting reticle overlay for Guide Mode."""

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
            canvas_bg = "#0B101D"

        canvas = tk.Canvas(win, width=w, height=h, bg=canvas_bg, highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        # Futuristic HUD targeting reticle
        r_out, r_in = 34, 22
        canvas.create_oval(x - r_out, y - r_out, x + r_out, y + r_out, outline="#0891B2", width=2)
        canvas.create_oval(x - r_in, y - r_in, x + r_in, y + r_in, outline="#00E5FF", width=3)
        canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#00E5FF", outline="#FFFFFF", width=1)
        # Crosshair ticks
        tick = 10
        canvas.create_line(x - r_out - tick, y, x - r_in + 2, y, fill="#00E5FF", width=2)
        canvas.create_line(x + r_in - 2, y, x + r_out + tick, y, fill="#00E5FF", width=2)
        canvas.create_line(x, y - r_out - tick, x, y - r_in + 2, fill="#00E5FF", width=2)
        canvas.create_line(x, y + r_in - 2, x, y + r_out + tick, fill="#00E5FF", width=2)

        bx = min(w - 300, max(18, x + 44))
        by = max(18, y - 24)
        txt_id = canvas.create_text(
            bx + 12, by + 10, text=label, anchor="nw",
            fill="#F1F5F9", font=("Segoe UI", 10, "bold"), width=260,
        )
        bbox = canvas.bbox(txt_id)
        if bbox:
            pad = 10
            rect_id = canvas.create_rectangle(
                bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad,
                fill="#0B101D", outline="#00E5FF", width=2,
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
    """Futuristic, voice-first floating HUD desktop assistant."""

    PLACEHOLDER = "Speak (Ctrl+Space) or type a command... e.g. 'Open YouTube on Edge'"
    COMPACT_H = 192
    EXPANDED_H = 385
    WIN_W = 760

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.96)
        except tk.TclError:
            pass
        self.root.configure(bg=THEME["accent"])

        # Center horizontally near top of screen
        sw = self.root.winfo_screenwidth()
        x_pos = max(20, (sw - self.WIN_W) // 2)
        self.root.geometry(f"{self.WIN_W}x{self.COMPACT_H}+{x_pos}+36")

        self.cfg = load_config()
        self.overlay = ScreenOverlay(root)
        self.running = False
        self.listening = False
        self.audio_chunks: list[bytes] = []
        self.audio_stream = None
        self.stop_event = threading.Event()
        self.last_esc_time = 0.0
        self.log_visible = False
        self._drag_x = 0
        self._drag_y = 0
        self._wave_phase = 0.0
        self._has_placeholder = True

        self._build_ui()
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Control-space>", lambda _e: self._toggle_voice())
        self.hotkey_listener = GlobalCtrlShiftListener(
            on_trigger=lambda: self.root.after(0, self.activate_window)
        )
        self.hotkey_listener.start()
        self._animate_hud()

    def _make_btn(
        self,
        parent: tk.Widget,
        text: str,
        command,
        bg: str = THEME["surface"],
        fg: str = THEME["text"],
        hover_bg: str = THEME["surface_hover"],
        font=("Segoe UI", 9, "bold"),
        padx: int = 12,
        pady: int = 6,
        border_color: str = THEME["border"],
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            disabledforeground=THEME["placeholder"],
            font=font,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=border_color,
            cursor="hand2",
            padx=padx,
            pady=pady,
        )
        btn._normal_bg = bg  # type: ignore[attr-defined]
        btn._hover_bg = hover_bg  # type: ignore[attr-defined]
        btn.bind("<Enter>", lambda _e: btn.configure(bg=btn._hover_bg) if str(btn["state"]) != "disabled" else None)
        btn.bind("<Leave>", lambda _e: btn.configure(bg=btn._normal_bg))
        return btn

    def _build_ui(self) -> None:
        # Inner dark frame inside 1px cyan glowing border
        self.shell = tk.Frame(self.root, bg=THEME["bg"])
        self.shell.pack(fill="both", expand=True, padx=1, pady=1)

        # --- Custom Draggable HUD Title Bar ---
        title_bar = tk.Frame(self.shell, bg="#080D18", height=34)
        title_bar.pack(fill="x")
        title_bar.pack_propagate(False)

        self.orb_canvas = tk.Canvas(title_bar, width=18, height=18, bg="#080D18", highlightthickness=0)
        self.orb_canvas.pack(side="left", padx=(12, 6), pady=8)
        self.orb_ring = self.orb_canvas.create_oval(2, 2, 16, 16, outline=THEME["accent"], width=1.5)
        self.orb_core = self.orb_canvas.create_oval(5, 5, 13, 13, fill=THEME["accent"], outline="")

        brand = tk.Label(
            title_bar,
            text="OPENDIVE",
            bg="#080D18",
            fg=THEME["accent"],
            font=("Segoe UI Semibold", 10, "bold"),
        )
        brand.pack(side="left")

        ver = tk.Label(
            title_bar,
            text=f"v{APP_VERSION}",
            bg="#080D18",
            fg=THEME["text_muted"],
            font=("Segoe UI", 8),
        )
        ver.pack(side="left", padx=(6, 10))

        self.model_pill = tk.Label(
            title_bar,
            text=f"  {self.cfg['model']}  ",
            bg=THEME["accent_bg"],
            fg=THEME["accent"],
            font=("Consolas", 8, "bold"),
            pady=2,
        )
        self.model_pill.pack(side="left")

        # Window controls
        close_btn = tk.Button(
            title_bar, text="×", command=self._on_close,
            bg="#080D18", fg=THEME["text_muted"], activebackground=THEME["danger"], activeforeground="#FFFFFF",
            font=("Segoe UI", 12, "bold"), relief="flat", bd=0, padx=10, cursor="hand2",
        )
        close_btn.pack(side="right", fill="y")
        min_btn = tk.Button(
            title_bar, text="—", command=self._minimize_window,
            bg="#080D18", fg=THEME["text_muted"], activebackground=THEME["surface_hover"], activeforeground=THEME["text"],
            font=("Segoe UI", 9, "bold"), relief="flat", bd=0, padx=10, cursor="hand2",
        )
        min_btn.pack(side="right", fill="y")

        # Drag bindings on title bar
        for widget in (title_bar, brand, ver, self.orb_canvas):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)

        # --- Main Command Row (Voice-First + Sleek Input) ---
        cmd_row = tk.Frame(self.shell, bg=THEME["bg"])
        cmd_row.pack(fill="x", padx=14, pady=(12, 6))

        self.voice_btn = self._make_btn(
            cmd_row,
            text="● SPEAK",
            command=self._toggle_voice,
            bg=THEME["accent_bg"],
            fg=THEME["accent"],
            hover_bg="#0E3A4F",
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=7,
            border_color=THEME["accent"],
        )
        self.voice_btn.pack(side="left", padx=(0, 8))

        # Live Voice Waveform Canvas (hidden until listening)
        self.wave_canvas = tk.Canvas(cmd_row, width=64, height=34, bg=THEME["bg"], highlightthickness=0)
        self.wave_bars = [
            self.wave_canvas.create_rectangle(4 + i * 9, 14, 9 + i * 9, 20, fill=THEME["accent"], outline="")
            for i in range(6)
        ]

        # Input container with glowing border
        input_box = tk.Frame(cmd_row, bg=THEME["input_bg"], highlightbackground=THEME["border"], highlightthickness=1)
        input_box.pack(side="left", fill="x", expand=True, ipady=4)
        self.input_box = input_box

        self.prompt_var = tk.StringVar(value=self.PLACEHOLDER)
        self.prompt_entry = tk.Entry(
            input_box,
            textvariable=self.prompt_var,
            bg=THEME["input_bg"],
            fg=THEME["placeholder"],
            insertbackground=THEME["accent"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 11),
        )
        self.prompt_entry.pack(fill="x", expand=True, padx=10, pady=3)
        self.prompt_entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.prompt_entry.bind("<FocusOut>", self._on_entry_focus_out)
        self.prompt_entry.bind("<Return>", lambda _e: self._start_task())

        self.run_btn = self._make_btn(
            cmd_row,
            text="RUN ▶",
            command=self._start_task,
            bg=THEME["accent"],
            fg="#04101B",
            hover_bg="#38BDF8",
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=7,
            border_color=THEME["accent"],
        )
        self.run_btn.pack(side="left", padx=(8, 4))

        self.stop_btn = self._make_btn(
            cmd_row,
            text="STOP",
            command=self._stop_task,
            bg=THEME["surface"],
            fg=THEME["text_muted"],
            hover_bg=THEME["danger_bg"],
            font=("Segoe UI", 9, "bold"),
            padx=11,
            pady=7,
            border_color=THEME["border"],
        )
        self.stop_btn.configure(state="disabled")
        self.stop_btn.pack(side="left")

        # --- Quick Action Chips Row ---
        quick_row = tk.Frame(self.shell, bg=THEME["bg"])
        quick_row.pack(fill="x", padx=14, pady=(2, 6))

        tk.Label(
            quick_row, text="QUICK:", bg=THEME["bg"], fg=THEME["placeholder"], font=("Segoe UI", 8, "bold")
        ).pack(side="left", padx=(0, 6))

        for label, command_text in QUICK_ACTIONS:
            chip = self._make_btn(
                quick_row,
                text=label,
                command=lambda c=command_text: self._run_quick_action(c),
                bg=THEME["surface"],
                fg=THEME["text_muted"],
                hover_bg=THEME["accent_bg"],
                font=("Segoe UI", 8),
                padx=9,
                pady=2,
                border_color=THEME["border"],
            )
            chip.pack(side="left", padx=(0, 6))

        # --- Control Bar (Segmented Mode Toggle + Utility Buttons) ---
        ctrl = tk.Frame(self.shell, bg=THEME["bg"])
        ctrl.pack(fill="x", padx=14, pady=(2, 8))

        self.mode_var = tk.StringVar(value="act")
        mode_wrap = tk.Frame(ctrl, bg=THEME["surface"], highlightbackground=THEME["border"], highlightthickness=1)
        mode_wrap.pack(side="left")

        self.act_btn = tk.Button(
            mode_wrap, text="ACT • Control PC", command=lambda: self._set_mode("act"),
            relief="flat", bd=0, font=("Segoe UI", 8, "bold"), padx=10, pady=4, cursor="hand2",
        )
        self.act_btn.pack(side="left")

        self.guide_btn = tk.Button(
            mode_wrap, text="GUIDE • Highlight", command=lambda: self._set_mode("guide"),
            relief="flat", bd=0, font=("Segoe UI", 8, "bold"), padx=10, pady=4, cursor="hand2",
        )
        self.guide_btn.pack(side="left")
        self._refresh_mode_buttons()

        self._make_btn(
            ctrl, text="Clear HUD", command=self.overlay.clear,
            font=("Segoe UI", 8, "bold"), padx=9, pady=4,
        ).pack(side="right")

        self.log_btn = self._make_btn(
            ctrl, text="Activity Log", command=self._toggle_log,
            font=("Segoe UI", 8, "bold"), padx=9, pady=4,
        )
        self.log_btn.pack(side="right", padx=6)

        self._make_btn(
            ctrl, text="Settings", command=self._open_settings,
            font=("Segoe UI", 8, "bold"), padx=9, pady=4,
        ).pack(side="right")

        # --- Collapsible Futuristic Terminal Log ---
        self.log_frame = tk.Frame(self.shell, bg=THEME["bg"])
        self.log_box = tk.Text(
            self.log_frame,
            height=9,
            bg="#070B14",
            fg="#A5F3FC",
            insertbackground=THEME["accent"],
            relief="flat",
            highlightbackground=THEME["border"],
            highlightthickness=1,
            font=("Consolas", 9),
            state="disabled",
            padx=8,
            pady=6,
        )
        self.log_box.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        # --- Bottom Status Strip ---
        status_bar = tk.Frame(self.shell, bg="#080D18", height=26)
        status_bar.pack(fill="x", side="bottom")
        status_bar.pack_propagate(False)

        self.status_var = tk.StringVar(
            value="READY  |  Ctrl+Shift: Wake App  |  Ctrl+Space: Speak  |  Esc x2: Stop"
        )
        tk.Label(
            status_bar,
            textvariable=self.status_var,
            bg="#080D18",
            fg=THEME["text_muted"],
            anchor="w",
            font=("Segoe UI", 8),
            padx=12,
        ).pack(fill="both", expand=True)

    # --- Window Dragging & Helpers ---
    def _start_drag(self, event) -> None:
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag(self, event) -> None:
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _minimize_window(self) -> None:
        self.root.overrideredirect(False)
        self.root.iconify()
        self.root.bind("<Map>", self._restore_frameless)

    def _restore_frameless(self, _event=None) -> None:
        if self.root.state() == "normal":
            self.root.overrideredirect(True)
            self.root.unbind("<Map>")

    def activate_window(self) -> None:
        """Bring OpenDive to the front, restore if minimized, and focus the command bar."""
        try:
            self.root.unbind("<Map>")
        except Exception:
            pass
        self.root.deiconify()
        try:
            self.root.state("normal")
        except tk.TclError:
            pass
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.lift()
        self.root.focus_force()
        if sys.platform.startswith("win"):
            try:
                hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        self.prompt_entry.focus_set()
        self.root.configure(bg="#FFFFFF")
        self.root.after(140, lambda: self.root.configure(bg=THEME["accent"]))
        self.status_var.set("ACTIVE (Ctrl+Shift)  |  Type or press Ctrl+Space to speak")

    def _on_close(self) -> None:
        if hasattr(self, "hotkey_listener"):
            self.hotkey_listener.stop()
        self._stop_task()
        self.root.destroy()

    def _on_entry_focus_in(self, _event=None) -> None:
        self.input_box.configure(highlightbackground=THEME["accent"])
        if self._has_placeholder:
            self.prompt_var.set("")
            self.prompt_entry.configure(fg=THEME["text"])
            self._has_placeholder = False

    def _on_entry_focus_out(self, _event=None) -> None:
        self.input_box.configure(highlightbackground=THEME["border"])
        if not self.prompt_var.get().strip():
            self._has_placeholder = True
            self.prompt_var.set(self.PLACEHOLDER)
            self.prompt_entry.configure(fg=THEME["placeholder"])

    def _set_prompt_text(self, text: str) -> None:
        self._has_placeholder = False
        self.prompt_entry.configure(fg=THEME["text"])
        self.prompt_var.set(text)

    def _get_prompt_text(self) -> str:
        if self._has_placeholder:
            return ""
        return self.prompt_var.get().strip()

    def _run_quick_action(self, command_text: str) -> None:
        if self.running:
            return
        self._set_prompt_text(command_text)
        self._start_task()

    def _set_mode(self, mode: str) -> None:
        self.mode_var.set(mode)
        self._refresh_mode_buttons()

    def _refresh_mode_buttons(self) -> None:
        mode = self.mode_var.get()
        if mode == "act":
            self.act_btn.configure(bg=THEME["accent_bg"], fg=THEME["accent"])
            self.guide_btn.configure(bg=THEME["surface"], fg=THEME["text_muted"])
        else:
            self.guide_btn.configure(bg=THEME["accent_bg"], fg=THEME["accent"])
            self.act_btn.configure(bg=THEME["surface"], fg=THEME["text_muted"])

    def _animate_hud(self) -> None:
        self._wave_phase += 0.35
        if self.listening:
            orb_color = THEME["danger"]
            for i, bar in enumerate(self.wave_bars):
                amp = 4 + int(11 * abs(math.sin(self._wave_phase + i * 0.7)))
                mid = 17
                self.wave_canvas.coords(bar, 4 + i * 9, mid - amp, 9 + i * 9, mid + amp)
                self.wave_canvas.itemconfig(bar, fill=THEME["danger"])
        elif self.running:
            orb_color = THEME["violet"]
        else:
            orb_color = THEME["success"] if self.cfg.get("api_key") or self.cfg.get("provider", "").startswith("Ollama") else THEME["accent"]

        pulse = 1.5 if int(self._wave_phase) % 2 == 0 else 2.5
        self.orb_canvas.itemconfig(self.orb_core, fill=orb_color)
        self.orb_canvas.itemconfig(self.orb_ring, outline=orb_color, width=pulse)
        self.root.after(70, self._animate_hud)

    def _toggle_log(self) -> None:
        self.log_visible = not self.log_visible
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if self.log_visible:
            self.log_frame.pack(fill="both", expand=True)
            self.root.geometry(f"{self.WIN_W}x{self.EXPANDED_H}+{x}+{y}")
            self.log_btn.configure(fg=THEME["accent"])
        else:
            self.log_frame.pack_forget()
            self.root.geometry(f"{self.WIN_W}x{self.COMPACT_H}+{x}+{y}")
            self.log_btn.configure(fg=THEME["text"])

    def _log(self, msg: str) -> None:
        def append() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"> {msg}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            self.status_var.set(msg[:110])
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

    # --- Voice Control (sounddevice + Gemini Native Audio / OpenAI Whisper) ---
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
        self.voice_btn.configure(
            text="■ STOP MIC",
            bg=THEME["danger_bg"],
            fg=THEME["danger"],
            highlightbackground=THEME["danger"],
        )
        self.voice_btn._normal_bg = THEME["danger_bg"]  # type: ignore[attr-defined]
        self.wave_canvas.pack(side="left", padx=(0, 8), before=self.input_box)
        self._log("Listening... Speak your command, then click STOP MIC (or Ctrl+Space).")

        def callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
            self.audio_chunks.append(bytes(indata))

        try:
            self.audio_stream = sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", callback=callback)
            self.audio_stream.start()
        except Exception as exc:
            self.listening = False
            self._reset_voice_btn()
            messagebox.showerror(APP_NAME, f"Microphone error: {exc}")

    def _reset_voice_btn(self) -> None:
        self.voice_btn.configure(
            text="● SPEAK",
            bg=THEME["accent_bg"],
            fg=THEME["accent"],
            highlightbackground=THEME["accent"],
        )
        self.voice_btn._normal_bg = THEME["accent_bg"]  # type: ignore[attr-defined]
        self.wave_canvas.pack_forget()

    def _finish_voice_recording(self, auto_run: bool) -> None:
        self.listening = False
        self._reset_voice_btn()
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
            self._log("Recording too short — click SPEAK and try again.")
            return

        self._log("Transcribing voice command...")
        wav_bytes = pcm16_to_wav_bytes(raw_pcm, 16000)

        def worker() -> None:
            try:
                transcript = transcribe_voice_command(self.cfg, wav_bytes)
                if not transcript:
                    self._log("Could not hear a command. Try speaking closer to the mic.")
                    return

                def apply() -> None:
                    self._set_prompt_text(transcript)
                    self._log(f"Heard: {transcript}")
                    if auto_run:
                        self._start_task()

                self.root.after(0, apply)
            except Exception as exc:
                self._log(f"Voice error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    # --- Task Execution Loop ---
    def _start_task(self) -> None:
        if self.running:
            return
        goal = self._get_prompt_text()
        if not goal:
            messagebox.showinfo(APP_NAME, "Click SPEAK (Ctrl+Space) or type what you want OpenDive to do.")
            return
        self.stop_event.clear()
        self.running = True
        self.run_btn.configure(state="disabled")
        self.voice_btn.configure(state="disabled")
        self.stop_btn.configure(
            state="normal",
            bg=THEME["danger_bg"],
            fg=THEME["danger"],
            highlightbackground=THEME["danger"],
        )
        self.stop_btn._normal_bg = THEME["danger_bg"]  # type: ignore[attr-defined]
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
                self._log(f"Step {step}: Scanning screen ({self.cfg['model']})...")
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
                    self._log(f"HUD Target ({px}, {py}): {label}")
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
                self.stop_btn.configure(
                    state="disabled",
                    bg=THEME["surface"],
                    fg=THEME["text_muted"],
                    highlightbackground=THEME["border"],
                )
                self.stop_btn._normal_bg = THEME["surface"]  # type: ignore[attr-defined]
                self.model_pill.configure(text=f"  {self.cfg['model']}  ")
            self.root.after(0, finish)

    # --- Futuristic Dark Settings Dialog ---
    def _open_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} Settings")
        win.geometry("500x435")
        win.attributes("-topmost", True)
        win.configure(bg=THEME["bg"])

        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Dark.TCombobox",
            fieldbackground=THEME["input_bg"],
            background=THEME["surface"],
            foreground=THEME["text"],
            arrowcolor=THEME["accent"],
            bordercolor=THEME["border"],
        )

        prov_var = tk.StringVar(value=self.cfg["provider"])
        key_var = tk.StringVar(value=self.cfg["api_key"])
        model_var = tk.StringVar(value=self.cfg["model"])
        url_var = tk.StringVar(value=self.cfg["base_url"])
        speed_var = tk.StringVar(value=self.cfg["mouse_speed"])
        auto_run_var = tk.BooleanVar(value=bool(self.cfg.get("voice_auto_run", True)))
        speak_var = tk.BooleanVar(value=bool(self.cfg.get("speak_replies", False)))
        show_key_var = tk.BooleanVar(value=False)

        def lbl(text: str) -> None:
            tk.Label(win, text=text, bg=THEME["bg"], fg=THEME["text_muted"], font=("Segoe UI", 9, "bold")).pack(
                anchor="w", padx=16, pady=(10, 3)
            )

        lbl("AI PROVIDER")
        cb = ttk.Combobox(win, textvariable=prov_var, values=list(PROVIDERS.keys()), state="readonly", style="Dark.TCombobox")
        cb.pack(fill="x", padx=16)

        lbl("API KEY (STORED LOCALLY — BLANK FOR OLLAMA)")
        krow = tk.Frame(win, bg=THEME["bg"])
        krow.pack(fill="x", padx=16)
        key_entry = tk.Entry(
            krow, textvariable=key_var, show="•",
            bg=THEME["input_bg"], fg=THEME["text"], insertbackground=THEME["accent"],
            relief="flat", highlightbackground=THEME["border"], highlightthickness=1, font=("Segoe UI", 10),
        )
        key_entry.pack(side="left", fill="x", expand=True, ipady=4)

        def toggle_key() -> None:
            key_entry.configure(show="" if show_key_var.get() else "•")

        tk.Checkbutton(
            krow, text="Show", variable=show_key_var, command=toggle_key,
            bg=THEME["bg"], fg=THEME["text_muted"], selectcolor=THEME["input_bg"],
            activebackground=THEME["bg"], activeforeground=THEME["text"],
        ).pack(side="left", padx=(8, 0))

        lbl("MODEL NAME")
        mrow = tk.Frame(win, bg=THEME["bg"])
        mrow.pack(fill="x", padx=16)
        model_cb = ttk.Combobox(
            mrow, textvariable=model_var,
            values=PROVIDERS.get(prov_var.get(), {}).get("models", []),
            style="Dark.TCombobox",
        )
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

        self._make_btn(
            mrow, text="Detect Models", command=detect_models,
            bg=THEME["accent_bg"], fg=THEME["accent"], border_color=THEME["accent"],
            font=("Segoe UI", 8, "bold"), padx=10, pady=3,
        ).pack(side="left", padx=(8, 0))

        def on_prov_change(_e=None) -> None:
            info = PROVIDERS.get(prov_var.get())
            if info:
                model_cb.configure(values=info["models"])
                model_var.set(info["default_model"])
                url_var.set(info["base_url"])

        cb.bind("<<ComboboxSelected>>", on_prov_change)

        lbl("BASE URL")
        tk.Entry(
            win, textvariable=url_var,
            bg=THEME["input_bg"], fg=THEME["text"], insertbackground=THEME["accent"],
            relief="flat", highlightbackground=THEME["border"], highlightthickness=1, font=("Consolas", 9),
        ).pack(fill="x", padx=16, ipady=4)

        lbl("MOUSE SPEED (ACT MODE)")
        ttk.Combobox(win, textvariable=speed_var, values=list(SPEED_DURATIONS.keys()), state="readonly", style="Dark.TCombobox").pack(
            fill="x", padx=16
        )

        tk.Checkbutton(
            win, text="Auto-run immediately after speaking", variable=auto_run_var,
            bg=THEME["bg"], fg=THEME["text"], selectcolor=THEME["input_bg"],
            activebackground=THEME["bg"], activeforeground=THEME["accent"], font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=(12, 2))

        tk.Checkbutton(
            win, text="Speak replies aloud (Windows TTS)", variable=speak_var,
            bg=THEME["bg"], fg=THEME["text"], selectcolor=THEME["input_bg"],
            activebackground=THEME["bg"], activeforeground=THEME["accent"], font=("Segoe UI", 9),
        ).pack(anchor="w", padx=16, pady=2)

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
            self.model_pill.configure(text=f"  {self.cfg['model']}  ")
            self.status_var.set(f"SAVED  |  Active model: {self.cfg['model']}")
            win.destroy()

        btns = tk.Frame(win, bg=THEME["bg"])
        btns.pack(fill="x", padx=16, pady=14)
        self._make_btn(
            btns, text="SAVE", command=save,
            bg=THEME["accent"], fg="#04101B", hover_bg="#38BDF8", border_color=THEME["accent"],
            font=("Segoe UI", 9, "bold"), padx=16, pady=5,
        ).pack(side="right")
        self._make_btn(
            btns, text="Cancel", command=win.destroy,
            font=("Segoe UI", 9), padx=12, pady=5,
        ).pack(side="right", padx=8)


def main() -> None:
    root = tk.Tk()
    OpenDiveApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
