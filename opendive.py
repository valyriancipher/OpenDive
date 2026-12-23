"""OpenDive — Open-Source Cross-Platform Skydive-Style Voice & Screen Assistant.

Runs on Windows, macOS, and Linux using your own API key (Gemini, OpenAI,
OpenRouter) or a 100% local Ollama vision model. Features a true floating
rounded top-center pill interface inspired by OpenAI Skydive, animated voice
orb & waveform (English/Hindi/Hinglish), glass on-screen annotations, global
Ctrl+Shift wake hotkey, mouse-takeover safety, and double-Escape kill switch.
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
APP_VERSION = "1.3.0"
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
    "Deliberate": 0.50,
    "Balanced": 0.22,
    "Fast": 0.07,
}

# Skydive-Inspired Frosted Dark Capsule Palette
SKYDIVE = {
    "chroma": "#010203",
    "pill_bg": "#15171C",
    "pill_border": "#2E333E",
    "pill_border_active": "#38BDF8",
    "surface": "#1F232C",
    "surface_hover": "#2B313E",
    "orb_idle": "#38BDF8",
    "orb_listen": "#F43F5E",
    "orb_act": "#A78BFA",
    "accent": "#38BDF8",
    "accent_soft": "#162A3A",
    "danger": "#F43F5E",
    "danger_soft": "#3A1622",
    "success": "#34D399",
    "text": "#F8FAFC",
    "muted": "#94A3B8",
    "placeholder": "#6B7280",
}

MODIFIER_VKS = {0x10, 0x11, 0xA0, 0xA1, 0xA2, 0xA3}  # Shift / Ctrl (generic + L/R)


def load_config(path: Path = CONFIG_PATH) -> dict:
    defaults = {
        "provider": "Gemini (Google AI Studio)",
        "api_key": "",
        "model": "gemini-3.5-flash-lite",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "mouse_speed": "Balanced",
        "max_steps": 15,
        "voice_auto_run": True,
        "speak_replies": False,
        "mouse_takeover": True,
    }
    if not path.exists():
        return defaults
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            defaults.update(saved)
    except (OSError, json.JSONDecodeError):
        pass

    # Migrate old speed labels to Skydive-style names
    speed_map = {"Slow (Easy to follow)": "Deliberate", "Normal": "Balanced"}
    if defaults.get("mouse_speed") in speed_map:
        defaults["mouse_speed"] = speed_map[defaults["mouse_speed"]]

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


def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    """Return smooth polygon coordinates for a true rounded pill / card on a Tk Canvas."""
    r = min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0)
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


def transcribe_voice_command(cfg: dict, wav_bytes: bytes) -> str:
    """Transcribe spoken command WAV bytes using Gemini native audio or OpenAI Whisper."""
    provider = cfg.get("provider", "")
    api_key = cfg.get("api_key", "").strip()
    base_url = cfg.get("base_url", "").strip().rstrip("/")
    model = cfg.get("model", "").strip()

    if provider.startswith("Gemini"):
        if not api_key:
            raise RuntimeError("Add your Gemini API key in Settings first.")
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
            raise RuntimeError("Add your OpenAI API key in Settings first.")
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
            raise RuntimeError("Add your Gemini API key in Settings first.")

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
        raise RuntimeError("Add your API key in Settings first.")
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
    """Skydive-style glass annotation & spotlight circle overlay."""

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
            canvas_bg = "#15171C"

        canvas = tk.Canvas(win, width=w, height=h, bg=canvas_bg, highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        # Clean Skydive glowing ring
        canvas.create_oval(x - 32, y - 32, x + 32, y + 32, outline="#0284C7", width=2)
        canvas.create_oval(x - 24, y - 24, x + 24, y + 24, outline="#38BDF8", width=4)
        canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#FFFFFF", outline="#38BDF8", width=2)

        bx = min(w - 310, max(20, x + 40))
        by = max(20, y - 22)
        txt_id = canvas.create_text(
            bx + 14, by + 11, text=label, anchor="nw",
            fill="#F8FAFC", font=("Segoe UI", 10, "bold"), width=265,
        )
        bbox = canvas.bbox(txt_id)
        if bbox:
            pad_x, pad_y = 14, 9
            pts = rounded_rect_points(bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y, 14)
            pill_id = canvas.create_polygon(pts, smooth=True, fill="#15171C", outline="#38BDF8", width=2)
            canvas.tag_raise(txt_id, pill_id)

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
    """True floating top-center Skydive-style capsule interface."""

    PLACEHOLDER = "Ask OpenDive or press Ctrl+Space to talk..."
    PILL_W = 670
    PILL_H = 62
    STATUS_H = 30
    LOG_H = 228

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)

        self._use_chroma = sys.platform.startswith("win")
        if self._use_chroma:
            self.root.configure(bg=SKYDIVE["chroma"])
            self.root.attributes("-transparentcolor", SKYDIVE["chroma"])
        else:
            self.root.configure(bg=SKYDIVE["pill_bg"])
            try:
                self.root.attributes("-alpha", 0.96)
            except tk.TclError:
                pass

        sw = self.root.winfo_screenwidth()
        x_pos = max(16, (sw - self.PILL_W) // 2)
        self.root.geometry(f"{self.PILL_W}x{self.PILL_H + self.STATUS_H}+{x_pos}+18")

        self.cfg = load_config()
        self.overlay = ScreenOverlay(root)
        self.running = False
        self.listening = False
        self.audio_chunks: list[bytes] = []
        self.audio_stream = None
        self.stop_event = threading.Event()
        self.last_esc_time = 0.0
        self.log_visible = False
        self.mode = "act"
        self._drag_x = 0
        self._drag_y = 0
        self._phase = 0.0
        self._has_placeholder = True

        self._build_capsule_ui()
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Control-space>", lambda _e: self._toggle_voice())
        self.root.bind("<Control-d>", lambda _e: self.prompt_entry.focus_set())
        self.hotkey_listener = GlobalCtrlShiftListener(
            on_trigger=lambda: self.root.after(0, self.activate_window)
        )
        self.hotkey_listener.start()
        self._animate()

    def _build_capsule_ui(self) -> None:
        bg_key = SKYDIVE["chroma"] if self._use_chroma else SKYDIVE["pill_bg"]
        self.canvas = tk.Canvas(
            self.root,
            width=self.PILL_W,
            height=self.PILL_H + self.STATUS_H,
            bg=bg_key,
            highlightthickness=0,
        )
        self.canvas.pack(fill="both", expand=True)

        # Main Skydive Floating Capsule
        pill_pts = rounded_rect_points(2, 2, self.PILL_W - 2, self.PILL_H - 2, 29)
        self.pill_shape = self.canvas.create_polygon(
            pill_pts,
            smooth=True,
            fill=SKYDIVE["pill_bg"],
            outline=SKYDIVE["pill_border"],
            width=1.5,
        )

        # Subtle floating status caption pill right under the main capsule
        st_pts = rounded_rect_points(90, self.PILL_H + 4, self.PILL_W - 90, self.PILL_H + self.STATUS_H - 2, 11)
        self.status_pill = self.canvas.create_polygon(
            st_pts,
            smooth=True,
            fill="#101217",
            outline="#252A34",
            width=1,
        )
        self.status_text_id = self.canvas.create_text(
            self.PILL_W // 2,
            self.PILL_H + 16,
            text=f"Ctrl+Shift: Wake  •  Ctrl+Space: Speak  •  {self.cfg['model']}",
            fill=SKYDIVE["muted"],
            font=("Segoe UI", 8),
        )

        # Left: Animated Skydive Voice Orb / Equalizer Button (x=32, y=31)
        self.orb_bg = self.canvas.create_oval(12, 11, 52, 51, fill=SKYDIVE["accent_soft"], outline=SKYDIVE["orb_idle"], width=2)
        self.orb_core = self.canvas.create_oval(23, 22, 41, 40, fill=SKYDIVE["orb_idle"], outline="")
        self.wave_bars = [
            self.canvas.create_line(22 + i * 5, 31, 22 + i * 5, 31, fill="#FFFFFF", width=2.5, capstyle="round", state="hidden")
            for i in range(5)
        ]
        for item in [self.orb_bg, self.orb_core, *self.wave_bars]:
            self.canvas.tag_bind(item, "<Button-1>", lambda _e: self._toggle_voice())

        # Center: Seamless Borderless Command Input
        self.prompt_var = tk.StringVar(value=self.PLACEHOLDER)
        self.prompt_entry = tk.Entry(
            self.root,
            textvariable=self.prompt_var,
            bg=SKYDIVE["pill_bg"],
            fg=SKYDIVE["placeholder"],
            insertbackground=SKYDIVE["accent"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 11),
            width=36,
        )
        self.prompt_entry.bind("<FocusIn>", self._on_focus_in)
        self.prompt_entry.bind("<FocusOut>", self._on_focus_out)
        self.prompt_entry.bind("<Return>", lambda _e: self._start_task())
        self.canvas.create_window(64, 31, window=self.prompt_entry, anchor="w", width=338, height=30)

        # Right-side clean Skydive controls
        # 1. Act / Guide Pill Switch
        self.mode_btn = tk.Button(
            self.root,
            text="Act",
            command=self._toggle_mode,
            bg=SKYDIVE["accent_soft"],
            fg=SKYDIVE["accent"],
            activebackground=SKYDIVE["surface_hover"],
            activeforeground=SKYDIVE["accent"],
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            cursor="hand2",
            padx=10,
            pady=4,
        )
        self.canvas.create_window(442, 31, window=self.mode_btn, width=60, height=28)

        # 2. Primary Action Button (Send ▶ / Stop ■)
        self.action_btn = tk.Button(
            self.root,
            text="▶",
            command=self._on_action_btn,
            bg=SKYDIVE["accent"],
            fg="#07131D",
            activebackground="#7DD3FC",
            activeforeground="#07131D",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            bd=0,
            cursor="hand2",
        )
        self.canvas.create_window(494, 31, window=self.action_btn, width=34, height=30)

        # 3. Activity Drawer Toggle (≡)
        self.log_btn = self._icon_btn("≡", self._toggle_log, tooltip_x=534)
        # 4. Settings (⚙)
        self.settings_btn = self._icon_btn("⚙", self._open_settings, tooltip_x=572)
        # 5. Minimize / Hide (—)
        self.min_btn = self._icon_btn("—", self._minimize_window, tooltip_x=610)
        # 6. Close (×)
        self.close_btn = self._icon_btn("×", self._on_close, tooltip_x=644, hover_bg=SKYDIVE["danger_soft"], hover_fg=SKYDIVE["danger"])

        # Drag capsule anywhere on empty background
        self.canvas.tag_bind(self.pill_shape, "<ButtonPress-1>", self._start_drag)
        self.canvas.tag_bind(self.pill_shape, "<B1-Motion>", self._on_drag)
        self.canvas.tag_bind(self.status_pill, "<ButtonPress-1>", self._start_drag)
        self.canvas.tag_bind(self.status_pill, "<B1-Motion>", self._on_drag)

        # Collapsible Glass Activity Drawer (drawn below pill when toggled)
        self.drawer_frame = tk.Frame(self.root, bg=SKYDIVE["pill_bg"], highlightbackground=SKYDIVE["pill_border"], highlightthickness=1)
        drawer_hdr = tk.Frame(self.drawer_frame, bg="#101217", height=26)
        drawer_hdr.pack(fill="x")
        tk.Label(drawer_hdr, text="ACTIVITY FEED", bg="#101217", fg=SKYDIVE["muted"], font=("Segoe UI", 8, "bold"), padx=10).pack(side="left", pady=4)
        tk.Button(
            drawer_hdr, text="Clear Overlay", command=self.overlay.clear,
            bg="#101217", fg=SKYDIVE["accent"], relief="flat", bd=0, font=("Segoe UI", 8), cursor="hand2", padx=8,
        ).pack(side="right")

        self.log_box = tk.Text(
            self.drawer_frame,
            height=9,
            bg=SKYDIVE["pill_bg"],
            fg="#CBD5E1",
            relief="flat",
            bd=0,
            font=("Consolas", 9),
            state="disabled",
            padx=10,
            pady=6,
        )
        self.log_box.pack(fill="both", expand=True)
        self.drawer_win_id: int | None = None

    def _icon_btn(self, text: str, command, tooltip_x: int, hover_bg: str = SKYDIVE["surface_hover"], hover_fg: str = SKYDIVE["text"]) -> tk.Button:
        btn = tk.Button(
            self.root,
            text=text,
            command=command,
            bg=SKYDIVE["surface"],
            fg=SKYDIVE["muted"],
            activebackground=hover_bg,
            activeforeground=hover_fg,
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            bd=0,
            cursor="hand2",
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg, fg=hover_fg))
        btn.bind("<Leave>", lambda _e: btn.configure(bg=SKYDIVE["surface"], fg=SKYDIVE["muted"]))
        self.canvas.create_window(tooltip_x, 31, window=btn, width=30, height=30)
        return btn

    # --- Window Movement, Wake & Focus ---
    def _start_drag(self, event) -> None:
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag(self, event) -> None:
        self.root.geometry(f"+{event.x_root - self._drag_x}+{event.y_root - self._drag_y}")

    def _minimize_window(self) -> None:
        self.root.withdraw()

    def activate_window(self) -> None:
        """Wake and focus OpenDive from anywhere (Ctrl+Shift)."""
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
        self.canvas.itemconfig(self.pill_shape, outline=SKYDIVE["pill_border_active"], width=2)
        self.root.after(220, lambda: self.canvas.itemconfig(self.pill_shape, outline=SKYDIVE["pill_border"], width=1.5))
        self._set_status("Active (Ctrl+Shift)  •  Type or press Ctrl+Space to speak")

    def _on_close(self) -> None:
        if hasattr(self, "hotkey_listener"):
            self.hotkey_listener.stop()
        self._stop_task()
        self.root.destroy()

    def _on_focus_in(self, _event=None) -> None:
        self.canvas.itemconfig(self.pill_shape, outline=SKYDIVE["pill_border_active"])
        if self._has_placeholder:
            self.prompt_var.set("")
            self.prompt_entry.configure(fg=SKYDIVE["text"])
            self._has_placeholder = False

    def _on_focus_out(self, _event=None) -> None:
        self.canvas.itemconfig(self.pill_shape, outline=SKYDIVE["pill_border"])
        if not self.prompt_var.get().strip():
            self._has_placeholder = True
            self.prompt_var.set(self.PLACEHOLDER)
            self.prompt_entry.configure(fg=SKYDIVE["placeholder"])

    def _set_prompt_text(self, text: str) -> None:
        self._has_placeholder = False
        self.prompt_entry.configure(fg=SKYDIVE["text"])
        self.prompt_var.set(text)

    def _get_prompt_text(self) -> str:
        return "" if self._has_placeholder else self.prompt_var.get().strip()

    def _toggle_mode(self) -> None:
        self.mode = "guide" if self.mode == "act" else "act"
        if self.mode == "act":
            self.mode_btn.configure(text="Act", bg=SKYDIVE["accent_soft"], fg=SKYDIVE["accent"])
            self._set_status("Act Mode — OpenDive will click, type & open apps for you")
        else:
            self.mode_btn.configure(text="Guide", bg="#26203A", fg="#C4B5FD")
            self._set_status("Guide Mode — OpenDive highlights where to click without moving your mouse")

    def _on_action_btn(self) -> None:
        if self.running:
            self._stop_task()
        else:
            self._start_task()

    def _toggle_log(self) -> None:
        self.log_visible = not self.log_visible
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if self.log_visible:
            total_h = self.PILL_H + self.STATUS_H + self.LOG_H
            self.canvas.configure(height=total_h)
            self.root.geometry(f"{self.PILL_W}x{total_h}+{x}+{y}")
            if self.drawer_win_id is None:
                self.drawer_win_id = self.canvas.create_window(
                    self.PILL_W // 2, self.PILL_H + self.STATUS_H + 4,
                    window=self.drawer_frame, anchor="n", width=self.PILL_W - 28, height=self.LOG_H - 12,
                )
        else:
            if self.drawer_win_id is not None:
                self.canvas.delete(self.drawer_win_id)
                self.drawer_win_id = None
            total_h = self.PILL_H + self.STATUS_H
            self.canvas.configure(height=total_h)
            self.root.geometry(f"{self.PILL_W}x{total_h}+{x}+{y}")

    def _set_status(self, msg: str) -> None:
        self.canvas.itemconfig(self.status_text_id, text=msg[:82])

    def _log(self, msg: str) -> None:
        def append() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"• {msg}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            self._set_status(msg)
        self.root.after(0, append)

    def _animate(self) -> None:
        self._phase += 0.28
        if self.listening:
            self.canvas.itemconfig(self.orb_bg, fill=SKYDIVE["danger_soft"], outline=SKYDIVE["orb_listen"])
            self.canvas.itemconfig(self.orb_core, state="hidden")
            for i, bar in enumerate(self.wave_bars):
                amp = 3 + 9 * abs(math.sin(self._phase * 1.4 + i * 0.75))
                bx = 22 + i * 5
                self.canvas.coords(bar, bx, 31 - amp, bx, 31 + amp)
                self.canvas.itemconfig(bar, state="normal")
        elif self.running:
            self.canvas.itemconfig(self.orb_bg, fill="#241D3B", outline=SKYDIVE["orb_act"])
            self.canvas.itemconfig(self.orb_core, state="normal", fill=SKYDIVE["orb_act"])
            r = 7 + 2.5 * math.sin(self._phase * 1.6)
            self.canvas.coords(self.orb_core, 32 - r, 31 - r, 32 + r, 31 + r)
            for bar in self.wave_bars:
                self.canvas.itemconfig(bar, state="hidden")
        else:
            self.canvas.itemconfig(self.orb_bg, fill=SKYDIVE["accent_soft"], outline=SKYDIVE["orb_idle"])
            self.canvas.itemconfig(self.orb_core, state="normal", fill=SKYDIVE["orb_idle"])
            r = 8 + 1.2 * math.sin(self._phase * 0.6)
            self.canvas.coords(self.orb_core, 32 - r, 31 - r, 32 + r, 31 + r)
            for bar in self.wave_bars:
                self.canvas.itemconfig(bar, state="hidden")
        self.root.after(60, self._animate)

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
        self._log("Stopped.")

    # --- Voice Control ---
    def _toggle_voice(self) -> None:
        if self.running:
            return
        if self.listening:
            self._finish_voice_recording(auto_run=bool(self.cfg.get("voice_auto_run", True)))
            return
        try:
            import sounddevice as sd
        except ImportError:
            messagebox.showwarning(APP_NAME, "Microphone capture requires sounddevice.\n\nRun: pip install sounddevice")
            return

        self.audio_chunks = []
        self.listening = True
        self._log("Listening... Speak now, then click orb (or Ctrl+Space) to send.")

        def callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
            self.audio_chunks.append(bytes(indata))

        try:
            self.audio_stream = sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", callback=callback)
            self.audio_stream.start()
        except Exception as exc:
            self.listening = False
            messagebox.showerror(APP_NAME, f"Microphone error: {exc}")

    def _finish_voice_recording(self, auto_run: bool) -> None:
        self.listening = False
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
            self._log("Too short — click the orb and speak again.")
            return

        self._log("Transcribing...")
        wav_bytes = pcm16_to_wav_bytes(raw_pcm, 16000)

        def worker() -> None:
            try:
                transcript = transcribe_voice_command(self.cfg, wav_bytes)
                if not transcript:
                    self._log("Didn't catch that — try speaking closer to the mic.")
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

    # --- Task Loop with Skydive-Style Mouse Takeover Safety ---
    def _start_task(self) -> None:
        if self.running:
            return
        goal = self._get_prompt_text()
        if not goal:
            self._set_status("Click the blue orb (Ctrl+Space) or type a command first")
            return
        self.stop_event.clear()
        self.running = True
        self.action_btn.configure(text="■", bg=SKYDIVE["danger"], fg="#FFFFFF", activebackground="#FB7185")
        self.overlay.clear()
        threading.Thread(target=self._run_loop, args=(goal, self.mode), daemon=True).start()

    def _run_loop(self, goal: str, mode: str) -> None:
        history: list[str] = []
        max_steps = 1 if mode == "guide" else int(self.cfg.get("max_steps", 15))
        duration = SPEED_DURATIONS.get(self.cfg.get("mouse_speed", "Balanced"), 0.22)
        last_mouse_pos: tuple[int, int] | None = None

        try:
            for step in range(1, max_steps + 1):
                if self.stop_event.is_set():
                    break
                self._log(f"Step {step}: Watching screen ({self.cfg['model']})...")
                self.root.after(0, self.root.withdraw)
                time.sleep(0.16)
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
                    msg = str(action_obj.get("message", "Done."))
                    self._log(f"Done: {msg}")
                    if self.cfg.get("speak_replies"):
                        speak_text_async(msg)
                    break

                if act == "annotate":
                    px, py = norm_to_screen(action_obj.get("x", 500), action_obj.get("y", 500), w, h)
                    label = str(action_obj.get("label") or note)
                    self.root.after(0, lambda x=px, y=py, l=label: self.overlay.show_annotation(x, y, l))
                    self._log(f"Guide: {label}")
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

                # Skydive-style mouse takeover check
                if self.cfg.get("mouse_takeover", True) and last_mouse_pos is not None:
                    cur = pyautogui.position()
                    if math.hypot(cur[0] - last_mouse_pos[0], cur[1] - last_mouse_pos[1]) > 45:
                        self._log("Paused — you took over the mouse.")
                        break

                if act == "open_url":
                    url = str(action_obj.get("url", "")).strip()
                    if url.startswith(("http://", "https://")):
                        self._log(f"Opening {url}")
                        webbrowser.open(url)
                        time.sleep(1.4)
                elif act == "click":
                    px, py = norm_to_screen(action_obj.get("x", 500), action_obj.get("y", 500), w, h)
                    btn = str(action_obj.get("button", "left"))
                    clicks = int(action_obj.get("clicks", 1))
                    self._log(f"{note}")
                    pyautogui.moveTo(px, py, duration=duration)
                    pyautogui.click(x=px, y=py, clicks=clicks, button=btn)
                    last_mouse_pos = pyautogui.position()
                elif act == "type":
                    txt = str(action_obj.get("text", ""))
                    self._log(f"Typing '{txt[:35]}'")
                    pyautogui.write(txt, interval=0.02)
                    if action_obj.get("press_enter"):
                        pyautogui.press("enter")
                    last_mouse_pos = pyautogui.position()
                elif act == "press_key":
                    key = str(action_obj.get("key", "")).lower()
                    if key:
                        self._log(f"Key '{key}'")
                        pyautogui.press(key)
                elif act == "hotkey":
                    keys = [str(k).lower() for k in action_obj.get("keys", [])]
                    if keys:
                        self._log(f"Shortcut {'+'.join(keys)}")
                        pyautogui.hotkey(*keys)
                elif act == "scroll":
                    amt = int(action_obj.get("amount", -300))
                    self._log(f"Scrolling {amt}")
                    pyautogui.scroll(amt)
                elif act == "wait":
                    secs = min(5.0, max(0.2, float(action_obj.get("seconds", 1.0))))
                    self._log(f"Waiting {secs:.1f}s...")
                    time.sleep(secs)
                else:
                    self._log(f"Unknown action '{act}', stopping.")
                    break

                history.append(f"Step {step}: {act} ({note})")
                time.sleep(0.45)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:260]
            self._log(f"API HTTP {exc.code}: {body}")
        except Exception as exc:
            self._log(f"Error: {exc}")
        finally:
            def finish() -> None:
                self.running = False
                self.action_btn.configure(text="▶", bg=SKYDIVE["accent"], fg="#07131D", activebackground="#7DD3FC")
            self.root.after(0, finish)

    # --- Settings Sheet ---
    def _open_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} Settings")
        win.geometry("480x460")
        win.attributes("-topmost", True)
        win.configure(bg=SKYDIVE["pill_bg"])

        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Skydive.TCombobox",
            fieldbackground=SKYDIVE["surface"],
            background=SKYDIVE["surface"],
            foreground=SKYDIVE["text"],
            arrowcolor=SKYDIVE["accent"],
            bordercolor=SKYDIVE["pill_border"],
        )

        prov_var = tk.StringVar(value=self.cfg["provider"])
        key_var = tk.StringVar(value=self.cfg["api_key"])
        model_var = tk.StringVar(value=self.cfg["model"])
        url_var = tk.StringVar(value=self.cfg["base_url"])
        speed_var = tk.StringVar(value=self.cfg.get("mouse_speed", "Balanced"))
        auto_run_var = tk.BooleanVar(value=bool(self.cfg.get("voice_auto_run", True)))
        speak_var = tk.BooleanVar(value=bool(self.cfg.get("speak_replies", False)))
        takeover_var = tk.BooleanVar(value=bool(self.cfg.get("mouse_takeover", True)))
        show_key_var = tk.BooleanVar(value=False)

        def lbl(text: str) -> None:
            tk.Label(win, text=text, bg=SKYDIVE["pill_bg"], fg=SKYDIVE["muted"], font=("Segoe UI", 8, "bold")).pack(
                anchor="w", padx=18, pady=(10, 3)
            )

        lbl("AI PROVIDER")
        cb = ttk.Combobox(win, textvariable=prov_var, values=list(PROVIDERS.keys()), state="readonly", style="Skydive.TCombobox")
        cb.pack(fill="x", padx=18)

        lbl("API KEY (LOCAL ONLY — BLANK FOR OLLAMA)")
        krow = tk.Frame(win, bg=SKYDIVE["pill_bg"])
        krow.pack(fill="x", padx=18)
        key_entry = tk.Entry(
            krow, textvariable=key_var, show="•",
            bg=SKYDIVE["surface"], fg=SKYDIVE["text"], insertbackground=SKYDIVE["accent"],
            relief="flat", highlightbackground=SKYDIVE["pill_border"], highlightthickness=1, font=("Segoe UI", 10),
        )
        key_entry.pack(side="left", fill="x", expand=True, ipady=4)

        tk.Checkbutton(
            krow, text="Show", variable=show_key_var,
            command=lambda: key_entry.configure(show="" if show_key_var.get() else "•"),
            bg=SKYDIVE["pill_bg"], fg=SKYDIVE["muted"], selectcolor=SKYDIVE["surface"],
            activebackground=SKYDIVE["pill_bg"], activeforeground=SKYDIVE["text"],
        ).pack(side="left", padx=(8, 0))

        lbl("MODEL")
        mrow = tk.Frame(win, bg=SKYDIVE["pill_bg"])
        mrow.pack(fill="x", padx=18)
        model_cb = ttk.Combobox(
            mrow, textvariable=model_var,
            values=PROVIDERS.get(prov_var.get(), {}).get("models", []),
            style="Skydive.TCombobox",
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

        tk.Button(
            mrow, text="Detect", command=detect_models,
            bg=SKYDIVE["accent_soft"], fg=SKYDIVE["accent"], relief="flat", bd=0,
            font=("Segoe UI", 8, "bold"), padx=10, pady=4, cursor="hand2",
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
            bg=SKYDIVE["surface"], fg=SKYDIVE["text"], insertbackground=SKYDIVE["accent"],
            relief="flat", highlightbackground=SKYDIVE["pill_border"], highlightthickness=1, font=("Consolas", 9),
        ).pack(fill="x", padx=18, ipady=4)

        lbl("ACTION SPEED")
        ttk.Combobox(win, textvariable=speed_var, values=list(SPEED_DURATIONS.keys()), state="readonly", style="Skydive.TCombobox").pack(
            fill="x", padx=18
        )

        for text, var in [
            ("Auto-run immediately after speaking", auto_run_var),
            ("Pause automatically if I move my mouse", takeover_var),
            ("Speak replies aloud (Windows TTS)", speak_var),
        ]:
            tk.Checkbutton(
                win, text=text, variable=var,
                bg=SKYDIVE["pill_bg"], fg=SKYDIVE["text"], selectcolor=SKYDIVE["surface"],
                activebackground=SKYDIVE["pill_bg"], activeforeground=SKYDIVE["accent"], font=("Segoe UI", 9),
            ).pack(anchor="w", padx=18, pady=(6, 0))

        def save() -> None:
            self.cfg.update({
                "provider": prov_var.get(),
                "api_key": key_var.get().strip(),
                "model": model_var.get().strip(),
                "base_url": url_var.get().strip(),
                "mouse_speed": speed_var.get(),
                "voice_auto_run": auto_run_var.get(),
                "mouse_takeover": takeover_var.get(),
                "speak_replies": speak_var.get(),
            })
            save_config(self.cfg)
            self._set_status(f"Saved  •  {self.cfg['model']}  •  Ctrl+Shift to wake")
            win.destroy()

        btns = tk.Frame(win, bg=SKYDIVE["pill_bg"])
        btns.pack(fill="x", padx=18, pady=14)
        tk.Button(
            btns, text="Save", command=save,
            bg=SKYDIVE["accent"], fg="#07131D", relief="flat", bd=0,
            font=("Segoe UI", 9, "bold"), padx=18, pady=6, cursor="hand2",
        ).pack(side="right")
        tk.Button(
            btns, text="Cancel", command=win.destroy,
            bg=SKYDIVE["surface"], fg=SKYDIVE["text"], relief="flat", bd=0,
            font=("Segoe UI", 9), padx=14, pady=6, cursor="hand2",
        ).pack(side="right", padx=8)


def main() -> None:
    root = tk.Tk()
    OpenDiveApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
