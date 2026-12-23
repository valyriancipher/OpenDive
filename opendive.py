"""OpenDive — Open-Source Cross-Platform Skydive-Style Live Voice & Screen Assistant.

Runs on Windows, macOS, and Linux using your own API key (Gemini, OpenAI,
OpenRouter) or a 100% local Ollama vision model. Features Skydive's crisp
light frosted-glass top-center floating capsule, continuous hands-free Live
Voice conversation (auto-VAD in English/Hindi/Hinglish), reliable global
Ctrl+Shift wake hotkey, optional Start-with-Windows auto-launch, glass
on-screen annotations, mouse-takeover safety, and double-Escape kill switch.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import math
import re
import struct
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
APP_VERSION = "1.4.0"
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

# Authentic OpenAI Skydive Light Frosted-Glass Palette (macOS Liquid Glass aesthetic)
SKYDIVE_THEMES = {
    "Skydive Glass (Light)": {
        "chroma": "#010203",
        "pill_bg": "#F8FAFC",
        "pill_border": "#CBD5E1",
        "pill_border_active": "#0EA5E9",
        "status_bg": "#F1F5F9",
        "status_border": "#CBD5E1",
        "surface": "#E9EEF5",
        "surface_hover": "#DCE4F0",
        "orb_bg_idle": "#E0F2FE",
        "orb_idle": "#0284C7",
        "orb_bg_listen": "#FFE4E6",
        "orb_listen": "#E11D48",
        "orb_bg_act": "#EDE9FE",
        "orb_act": "#7C3AED",
        "accent": "#0284C7",
        "accent_soft": "#E0F2FE",
        "accent_fg": "#FFFFFF",
        "guide_soft": "#EDE9FE",
        "guide_fg": "#6D28D9",
        "danger": "#E11D48",
        "danger_soft": "#FFE4E6",
        "text": "#0F172A",
        "muted": "#475569",
        "placeholder": "#94A3B8",
        "wave_color": "#E11D48",
        "overlay_bg": "#F8FAFC",
        "overlay_fg": "#0F172A",
    },
    "Skydive Dark": {
        "chroma": "#010203",
        "pill_bg": "#16181D",
        "pill_border": "#2E333E",
        "pill_border_active": "#38BDF8",
        "status_bg": "#111318",
        "status_border": "#252A34",
        "surface": "#222630",
        "surface_hover": "#2D3340",
        "orb_bg_idle": "#162A3A",
        "orb_idle": "#38BDF8",
        "orb_bg_listen": "#3A1622",
        "orb_listen": "#F43F5E",
        "orb_bg_act": "#241D3B",
        "orb_act": "#A78BFA",
        "accent": "#38BDF8",
        "accent_soft": "#162A3A",
        "accent_fg": "#07131D",
        "guide_soft": "#26203A",
        "guide_fg": "#C4B5FD",
        "danger": "#F43F5E",
        "danger_soft": "#3A1622",
        "text": "#F8FAFC",
        "muted": "#94A3B8",
        "placeholder": "#6B7280",
        "wave_color": "#FFFFFF",
        "overlay_bg": "#16181D",
        "overlay_fg": "#F8FAFC",
    },
}

# Only check real typing/command keys when deciding whether Ctrl+Shift+<key> is another shortcut
CANCEL_VKS = (
    list(range(0x30, 0x3A))  # 0-9
    + list(range(0x41, 0x5B))  # A-Z
    + list(range(0x70, 0x7C))  # F1-F12
    + [0x09, 0x0D, 0x1B, 0x20, 0x2E]  # Tab, Enter, Esc, Space, Delete
)


def load_config(path: Path = CONFIG_PATH) -> dict:
    defaults = {
        "provider": "Gemini (Google AI Studio)",
        "api_key": "",
        "model": "gemini-3.5-flash-lite",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "theme": "Skydive Glass (Light)",
        "mouse_speed": "Balanced",
        "max_steps": 15,
        "voice_auto_run": True,
        "speak_replies": True,
        "mouse_takeover": True,
        "start_with_windows": False,
        "vad_threshold": 520,
    }
    if not path.exists():
        return defaults
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            defaults.update(saved)
    except (OSError, json.JSONDecodeError):
        pass

    speed_map = {"Slow (Easy to follow)": "Deliberate", "Normal": "Balanced"}
    if defaults.get("mouse_speed") in speed_map:
        defaults["mouse_speed"] = speed_map[defaults["mouse_speed"]]
    if defaults.get("theme") not in SKYDIVE_THEMES:
        defaults["theme"] = "Skydive Glass (Light)"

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


def set_windows_autostart(enabled: bool) -> bool:
    """Register or remove OpenDive in Windows current-user startup so Ctrl+Shift is always ready."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    cmd = f'"{sys.executable}" "{Path(__file__).resolve()}"'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute root-mean-square loudness of mono 16-bit PCM audio (pure Python)."""
    count = len(pcm_bytes) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm_bytes[: count * 2])
    return math.sqrt(sum(s * s for s in samples) / count)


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
            f"You are OpenDive, a friendly live voice & desktop guide looking at a {width}x{height} screenshot.\n"
            "Do NOT execute clicks. Show the user where to click or answer their question concisely.\n"
            "Use normalized coordinates where x=0 is left, x=1000 is right, y=0 is top, y=1000 is bottom.\n"
            "Respond with ONLY a single JSON object:\n"
            '{"action": "annotate", "x": 500, "y": 300, "label": "Short instruction", "message": "Brief spoken reply"}\n'
            "Or if answering a question / chatting without clicking:\n"
            '{"action": "done", "message": "Concise, natural spoken reply"}'
        )
    return (
        f"You are OpenDive, a friendly live voice & desktop assistant controlling a {width}x{height} screen.\n"
        "Use normalized coordinates where x=0 is left, x=1000 is right, y=0 is top, y=1000 is bottom.\n"
        "Choose ONE next action and respond with ONLY a single JSON object using one of these schemas:\n"
        '- {"action": "open_url", "url": "https://www.youtube.com", "note": "Opening YouTube"}\n'
        '- {"action": "click", "x": 500, "y": 300, "button": "left", "clicks": 1, "note": "why"}\n'
        '- {"action": "type", "text": "hello", "press_enter": true, "note": "why"}\n'
        '- {"action": "hotkey", "keys": ["ctrl", "t"], "note": "why"}\n'
        '- {"action": "press_key", "key": "enter", "note": "why"}\n'
        '- {"action": "scroll", "amount": -400, "note": "why"}\n'
        '- {"action": "wait", "seconds": 1.0, "note": "why"}\n'
        '- {"action": "annotate", "x": 500, "y": 300, "label": "Look here", "note": "why"}\n'
        '- {"action": "done", "message": "Short natural spoken reply confirming completion or answering user"}\n'
        "If the user is just talking or asking a question about the screen, use action 'done' with a short friendly reply. "
        "Prefer open_url for websites. Never delete files or make payments."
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
    r = min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0)
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


def transcribe_voice_command(cfg: dict, wav_bytes: bytes) -> str:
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
                        {"text": "Transcribe this spoken computer command verbatim as plain text (no quotes, no commentary). If only silence or background noise, return empty string."},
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

    raise RuntimeError("Live Voice supports Gemini or OpenAI (select either in Settings).")


def speak_text_async(text: str) -> None:
    if not sys.platform.startswith("win") or not text:
        return
    safe = text.replace("'", " ").replace('"', " ").replace("\n", " ")[:180]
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
    """Reliable Windows global Ctrl+Shift detector (triggers on clean tap or 0.14s hold; ignores Ctrl+Shift+<key>)."""

    def __init__(self, on_trigger, key_state_fn=None, clock_fn=None, poll_interval: float = 0.03) -> None:
        self.on_trigger = on_trigger
        self.poll_interval = poll_interval
        self._clock = clock_fn or time.monotonic
        self._stop = threading.Event()
        self._armed_at: float | None = None
        self._cancelled = False
        self._fired_this_hold = False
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
        ctrl = self._is_down(0x11) or self._is_down(0xA2) or self._is_down(0xA3)
        shift = self._is_down(0x10) or self._is_down(0xA0) or self._is_down(0xA1)
        now = self._clock()

        if ctrl and shift:
            if self._armed_at is None:
                self._armed_at = now
                self._cancelled = False
                self._fired_this_hold = False
            if not self._cancelled:
                for vk in CANCEL_VKS:
                    if self._is_down(vk):
                        self._cancelled = True
                        break
            # Fire immediately if cleanly held for 0.18s without any other key
            if not self._cancelled and not self._fired_this_hold and (now - self._armed_at) >= 0.18:
                self._fired_this_hold = True
                self.on_trigger()
                return True
            return False

        if self._armed_at is not None:
            should_fire = (not self._cancelled) and (not self._fired_this_hold)
            self._armed_at = None
            self._cancelled = False
            self._fired_this_hold = False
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
    """Skydive-style light/dark glass annotation & spotlight ring."""

    CHROMA = "#ff00ff"

    def __init__(self, root: tk.Tk, theme_getter) -> None:
        self.root = root
        self.theme_getter = theme_getter
        self.win: tk.Toplevel | None = None

    def show_annotation(self, x: int, y: int, label: str) -> None:
        self.clear()
        t = self.theme_getter()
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
            canvas_bg = t["overlay_bg"]

        canvas = tk.Canvas(win, width=w, height=h, bg=canvas_bg, highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        canvas.create_oval(x - 32, y - 32, x + 32, y + 32, outline="#7DD3FC", width=2)
        canvas.create_oval(x - 24, y - 24, x + 24, y + 24, outline=t["accent"], width=4)
        canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#FFFFFF", outline=t["accent"], width=2)

        bx = min(w - 310, max(20, x + 40))
        by = max(20, y - 22)
        txt_id = canvas.create_text(
            bx + 14, by + 11, text=label, anchor="nw",
            fill=t["overlay_fg"], font=("Segoe UI", 10, "bold"), width=265,
        )
        bbox = canvas.bbox(txt_id)
        if bbox:
            pad_x, pad_y = 14, 9
            pts = rounded_rect_points(bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y, 14)
            pill_id = canvas.create_polygon(pts, smooth=True, fill=t["overlay_bg"], outline=t["accent"], width=2)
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
    """Authentic Skydive-style light frosted-glass floating pill with Live Voice conversation."""

    PLACEHOLDER = "Talk live (click orb) or type here..."
    PILL_W = 680
    PILL_H = 62
    STATUS_H = 30
    LOG_H = 230

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)

        self.cfg = load_config()
        self.t = SKYDIVE_THEMES[self.cfg.get("theme", "Skydive Glass (Light)")]

        self._use_chroma = sys.platform.startswith("win")
        if self._use_chroma:
            self.root.configure(bg=self.t["chroma"])
            self.root.attributes("-transparentcolor", self.t["chroma"])
        else:
            self.root.configure(bg=self.t["pill_bg"])
            try:
                self.root.attributes("-alpha", 0.96)
            except tk.TclError:
                pass

        sw = self.root.winfo_screenwidth()
        x_pos = max(16, (sw - self.PILL_W) // 2)
        self.root.geometry(f"{self.PILL_W}x{self.PILL_H + self.STATUS_H}+{x_pos}+18")

        self.overlay = ScreenOverlay(root, lambda: self.t)
        self.running = False
        self.live_voice = False
        self.audio_stream = None
        self.stop_event = threading.Event()
        self.last_esc_time = 0.0
        self.log_visible = False
        self.mode = "act"
        self._drag_x = 0
        self._drag_y = 0
        self._phase = 0.0
        self._has_placeholder = True
        self._conversation_history: list[str] = []

        # Live Voice VAD state
        self._live_level = 0.0
        self._speech_buf: list[bytes] = []
        self._in_speech = False
        self._last_speech_ts = 0.0
        self._speech_start_ts = 0.0
        self._transcribing = False

        self._build_capsule_ui()
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Control-space>", lambda _e: self._toggle_live_voice())
        self.root.bind("<Control-d>", lambda _e: self.prompt_entry.focus_set())
        self.hotkey_listener = GlobalCtrlShiftListener(
            on_trigger=lambda: self.root.after(0, self.activate_window)
        )
        self.hotkey_listener.start()
        self._animate()

    def _build_capsule_ui(self) -> None:
        t = self.t
        bg_key = t["chroma"] if self._use_chroma else t["pill_bg"]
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
            pill_pts, smooth=True, fill=t["pill_bg"], outline=t["pill_border"], width=1.5,
        )

        # Slim floating status caption pill underneath
        st_pts = rounded_rect_points(76, self.PILL_H + 4, self.PILL_W - 76, self.PILL_H + self.STATUS_H - 2, 11)
        self.status_pill = self.canvas.create_polygon(
            st_pts, smooth=True, fill=t["status_bg"], outline=t["status_border"], width=1,
        )
        self.status_text_id = self.canvas.create_text(
            self.PILL_W // 2,
            self.PILL_H + 16,
            text=f"Ctrl+Shift: Wake  •  Click Blue Orb for Live Voice  •  {self.cfg['model']}",
            fill=t["muted"],
            font=("Segoe UI", 8),
        )

        # Left: Skydive Living Voice Orb / Live Audio Equalizer
        self.orb_bg = self.canvas.create_oval(12, 11, 52, 51, fill=t["orb_bg_idle"], outline=t["orb_idle"], width=2)
        self.orb_core = self.canvas.create_oval(23, 22, 41, 40, fill=t["orb_idle"], outline="")
        self.wave_bars = [
            self.canvas.create_line(22 + i * 5, 31, 22 + i * 5, 31, fill=t["wave_color"], width=2.5, capstyle="round", state="hidden")
            for i in range(5)
        ]
        for item in [self.orb_bg, self.orb_core, *self.wave_bars]:
            self.canvas.tag_bind(item, "<Button-1>", lambda _e: self._toggle_live_voice())

        # Center: Seamless Borderless Input
        self.prompt_var = tk.StringVar(value=self.PLACEHOLDER)
        self.prompt_entry = tk.Entry(
            self.root,
            textvariable=self.prompt_var,
            bg=t["pill_bg"],
            fg=t["placeholder"],
            insertbackground=t["accent"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 11),
            width=36,
        )
        self.prompt_entry.bind("<FocusIn>", self._on_focus_in)
        self.prompt_entry.bind("<FocusOut>", self._on_focus_out)
        self.prompt_entry.bind("<Return>", lambda _e: self._start_task())
        self.canvas.create_window(64, 31, window=self.prompt_entry, anchor="w", width=348, height=30)

        # Right-side clean Skydive controls
        self.mode_btn = tk.Button(
            self.root, text="Act", command=self._toggle_mode,
            bg=t["accent_soft"], fg=t["accent"],
            activebackground=t["surface_hover"], activeforeground=t["accent"],
            font=("Segoe UI", 8, "bold"), relief="flat", bd=0, cursor="hand2", padx=10, pady=4,
        )
        self.canvas.create_window(452, 31, window=self.mode_btn, width=58, height=28)

        self.action_btn = tk.Button(
            self.root, text="▶", command=self._on_action_btn,
            bg=t["accent"], fg=t["accent_fg"],
            activebackground="#38BDF8", activeforeground=t["accent_fg"],
            font=("Segoe UI", 10, "bold"), relief="flat", bd=0, cursor="hand2",
        )
        self.canvas.create_window(504, 31, window=self.action_btn, width=34, height=30)

        self.log_btn = self._icon_btn("≡", self._toggle_log, tooltip_x=544)
        self.settings_btn = self._icon_btn("⚙", self._open_settings, tooltip_x=582)
        self.min_btn = self._icon_btn("—", self._minimize_window, tooltip_x=620)
        self.close_btn = self._icon_btn("×", self._on_close, tooltip_x=654, is_close=True)

        for tag_id in (self.pill_shape, self.status_pill):
            self.canvas.tag_bind(tag_id, "<ButtonPress-1>", self._start_drag)
            self.canvas.tag_bind(tag_id, "<B1-Motion>", self._on_drag)

        # Collapsible Activity Drawer
        self.drawer_frame = tk.Frame(self.root, bg=t["pill_bg"], highlightbackground=t["pill_border"], highlightthickness=1)
        self.drawer_hdr = tk.Frame(self.drawer_frame, bg=t["status_bg"], height=26)
        self.drawer_hdr.pack(fill="x")
        self.drawer_title = tk.Label(self.drawer_hdr, text="LIVE SESSION", bg=t["status_bg"], fg=t["muted"], font=("Segoe UI", 8, "bold"), padx=10)
        self.drawer_title.pack(side="left", pady=4)
        self.clear_ov_btn = tk.Button(
            self.drawer_hdr, text="Clear Overlay", command=self.overlay.clear,
            bg=t["status_bg"], fg=t["accent"], relief="flat", bd=0, font=("Segoe UI", 8, "bold"), cursor="hand2", padx=8,
        )
        self.clear_ov_btn.pack(side="right")

        self.log_box = tk.Text(
            self.drawer_frame, height=9, bg=t["pill_bg"], fg=t["text"],
            relief="flat", bd=0, font=("Segoe UI", 9), state="disabled", padx=10, pady=6,
        )
        self.log_box.pack(fill="both", expand=True)
        self.drawer_win_id: int | None = None

    def _icon_btn(self, text: str, command, tooltip_x: int, is_close: bool = False) -> tk.Button:
        t = self.t
        btn = tk.Button(
            self.root, text=text, command=command,
            bg=t["surface"], fg=t["muted"],
            activebackground=t["danger_soft"] if is_close else t["surface_hover"],
            activeforeground=t["danger"] if is_close else t["text"],
            font=("Segoe UI", 10, "bold"), relief="flat", bd=0, cursor="hand2",
        )
        btn._is_close = is_close  # type: ignore[attr-defined]
        btn.bind("<Enter>", lambda _e, b=btn: b.configure(
            bg=self.t["danger_soft"] if b._is_close else self.t["surface_hover"],
            fg=self.t["danger"] if b._is_close else self.t["text"],
        ))
        btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=self.t["surface"], fg=self.t["muted"]))
        self.canvas.create_window(tooltip_x, 31, window=btn, width=30, height=30)
        return btn

    def _apply_theme(self) -> None:
        t = SKYDIVE_THEMES[self.cfg.get("theme", "Skydive Glass (Light)")]
        self.t = t
        self.canvas.itemconfig(self.pill_shape, fill=t["pill_bg"], outline=t["pill_border"])
        self.canvas.itemconfig(self.status_pill, fill=t["status_bg"], outline=t["status_border"])
        self.canvas.itemconfig(self.status_text_id, fill=t["muted"])
        for bar in self.wave_bars:
            self.canvas.itemconfig(bar, fill=t["wave_color"])
        self.prompt_entry.configure(
            bg=t["pill_bg"],
            fg=t["placeholder"] if self._has_placeholder else t["text"],
            insertbackground=t["accent"],
        )
        for btn in (self.log_btn, self.settings_btn, self.min_btn, self.close_btn):
            btn.configure(bg=t["surface"], fg=t["muted"])
        if self.mode == "act":
            self.mode_btn.configure(bg=t["accent_soft"], fg=t["accent"])
        else:
            self.mode_btn.configure(bg=t["guide_soft"], fg=t["guide_fg"])
        if not self.running:
            self.action_btn.configure(bg=t["accent"], fg=t["accent_fg"])
        self.drawer_frame.configure(bg=t["pill_bg"], highlightbackground=t["pill_border"])
        self.drawer_hdr.configure(bg=t["status_bg"])
        self.drawer_title.configure(bg=t["status_bg"], fg=t["muted"])
        self.clear_ov_btn.configure(bg=t["status_bg"], fg=t["accent"])
        self.log_box.configure(bg=t["pill_bg"], fg=t["text"])

    # --- Window Movement, Reliable Windows Wake & Focus ---
    def _start_drag(self, event) -> None:
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag(self, event) -> None:
        self.root.geometry(f"+{event.x_root - self._drag_x}+{event.y_root - self._drag_y}")

    def _minimize_window(self) -> None:
        self.root.withdraw()

    def activate_window(self) -> None:
        """Reliably restore and force foreground focus on Windows when Ctrl+Shift is pressed."""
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
                user32 = ctypes.windll.user32
                kernel32 = ctypes.windll.kernel32
                hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
                fg = user32.GetForegroundWindow()
                cur_tid = kernel32.GetCurrentThreadId()
                fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(fg_tid, cur_tid, True)
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                # SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW with HWND_TOPMOST (-1)
                user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(fg_tid, cur_tid, False)
            except Exception:
                pass

        self.prompt_entry.focus_set()
        self.canvas.itemconfig(self.pill_shape, outline=self.t["pill_border_active"], width=2.2)
        self.root.after(280, lambda: self.canvas.itemconfig(self.pill_shape, outline=self.t["pill_border"], width=1.5))
        self._set_status("Awake (Ctrl+Shift)  •  Speak live or type a command")

    def _on_close(self) -> None:
        if hasattr(self, "hotkey_listener"):
            self.hotkey_listener.stop()
        self._stop_live_voice()
        self._stop_task()
        self.root.destroy()

    def _on_focus_in(self, _event=None) -> None:
        self.canvas.itemconfig(self.pill_shape, outline=self.t["pill_border_active"])
        if self._has_placeholder:
            self.prompt_var.set("")
            self.prompt_entry.configure(fg=self.t["text"])
            self._has_placeholder = False

    def _on_focus_out(self, _event=None) -> None:
        self.canvas.itemconfig(self.pill_shape, outline=self.t["pill_border"])
        if not self.prompt_var.get().strip():
            self._has_placeholder = True
            self.prompt_var.set(self.PLACEHOLDER)
            self.prompt_entry.configure(fg=self.t["placeholder"])

    def _set_prompt_text(self, text: str) -> None:
        self._has_placeholder = False
        self.prompt_entry.configure(fg=self.t["text"])
        self.prompt_var.set(text)

    def _get_prompt_text(self) -> str:
        return "" if self._has_placeholder else self.prompt_var.get().strip()

    def _toggle_mode(self) -> None:
        self.mode = "guide" if self.mode == "act" else "act"
        if self.mode == "act":
            self.mode_btn.configure(text="Act", bg=self.t["accent_soft"], fg=self.t["accent"])
            self._set_status("Act Mode — OpenDive clicks, types & opens apps for you")
        else:
            self.mode_btn.configure(text="Guide", bg=self.t["guide_soft"], fg=self.t["guide_fg"])
            self._set_status("Guide Mode — OpenDive highlights where to click")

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
        self.canvas.itemconfig(self.status_text_id, text=msg[:84])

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
        t = self.t
        if self.live_voice:
            self.canvas.itemconfig(self.orb_bg, fill=t["orb_bg_listen"], outline=t["orb_listen"])
            self.canvas.itemconfig(self.orb_core, state="hidden")
            lvl = min(1.0, self._live_level / 2200.0)
            for i, bar in enumerate(self.wave_bars):
                base_amp = 2.5 + 8.5 * max(0.15, lvl) * abs(math.sin(self._phase * 1.6 + i * 0.8))
                bx = 22 + i * 5
                self.canvas.coords(bar, bx, 31 - base_amp, bx, 31 + base_amp)
                self.canvas.itemconfig(bar, state="normal")
        elif self.running:
            self.canvas.itemconfig(self.orb_bg, fill=t["orb_bg_act"], outline=t["orb_act"])
            self.canvas.itemconfig(self.orb_core, state="normal", fill=t["orb_act"])
            r = 7 + 2.5 * math.sin(self._phase * 1.6)
            self.canvas.coords(self.orb_core, 32 - r, 31 - r, 32 + r, 31 + r)
            for bar in self.wave_bars:
                self.canvas.itemconfig(bar, state="hidden")
        else:
            self.canvas.itemconfig(self.orb_bg, fill=t["orb_bg_idle"], outline=t["orb_idle"])
            self.canvas.itemconfig(self.orb_core, state="normal", fill=t["orb_idle"])
            r = 8 + 1.2 * math.sin(self._phase * 0.6)
            self.canvas.coords(self.orb_core, 32 - r, 31 - r, 32 + r, 31 + r)
            for bar in self.wave_bars:
                self.canvas.itemconfig(bar, state="hidden")
        self.root.after(55, self._animate)

    def _on_escape(self, _event) -> None:
        now = time.time()
        if now - self.last_esc_time <= 1.0:
            self._stop_live_voice()
            self._stop_task()
        self.last_esc_time = now

    def _stop_task(self) -> None:
        self.stop_event.set()
        self.overlay.clear()
        self._log("Stopped.")

    # --- Continuous Hands-Free Live Voice Mode (Auto-VAD) ---
    def _toggle_live_voice(self) -> None:
        if self.live_voice:
            self._stop_live_voice()
            self._log("Live Voice paused. Click the orb anytime to talk again.")
            return
        try:
            import sounddevice as sd
        except ImportError:
            messagebox.showwarning(APP_NAME, "Microphone capture requires sounddevice.\n\nRun: pip install sounddevice")
            return

        self.live_voice = True
        self._speech_buf = []
        self._in_speech = False
        self._live_level = 0.0
        self._log("Live Voice ON — just talk naturally! Pause ~1s after each phrase.")

        threshold = float(self.cfg.get("vad_threshold", 520))

        def audio_callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
            if not self.live_voice:
                return
            chunk = bytes(indata)
            rms = compute_pcm16_rms(chunk)
            self._live_level = 0.65 * self._live_level + 0.35 * rms
            now = time.monotonic()

            if rms >= threshold:
                if not self._in_speech:
                    self._in_speech = True
                    self._speech_start_ts = now
                    self._speech_buf = []
                self._last_speech_ts = now
                self._speech_buf.append(chunk)
            elif self._in_speech:
                self._speech_buf.append(chunk)
                silence_secs = now - self._last_speech_ts
                speech_secs = now - self._speech_start_ts
                if silence_secs >= 1.15 or speech_secs >= 12.0:
                    utterance = b"".join(self._speech_buf)
                    self._speech_buf = []
                    self._in_speech = False
                    if len(utterance) >= 6400 and not self._transcribing:
                        self._dispatch_live_utterance(utterance)

        try:
            self.audio_stream = sd.RawInputStream(
                samplerate=16000, channels=1, dtype="int16", blocksize=1600, callback=audio_callback
            )
            self.audio_stream.start()
        except Exception as exc:
            self.live_voice = False
            messagebox.showerror(APP_NAME, f"Microphone error: {exc}")

    def _stop_live_voice(self) -> None:
        self.live_voice = False
        self._in_speech = False
        self._live_level = 0.0
        self._speech_buf = []
        if self.audio_stream is not None:
            try:
                self.audio_stream.stop()
                self.audio_stream.close()
            except Exception:
                pass
            self.audio_stream = None

    def _dispatch_live_utterance(self, raw_pcm: bytes) -> None:
        self._transcribing = True
        self._log("Hearing you...")
        wav_bytes = pcm16_to_wav_bytes(raw_pcm, 16000)

        def worker() -> None:
            try:
                transcript = transcribe_voice_command(self.cfg, wav_bytes).strip()
                if not transcript or len(transcript) < 2:
                    return
                lower = transcript.lower().strip(".!? ")
                if lower in {"stop", "cancel", "abort", "pause", "ruk jao", "band karo"}:
                    self.root.after(0, self._stop_task)
                    return

                def apply() -> None:
                    self._set_prompt_text(transcript)
                    self._log(f"You: {transcript}")
                    if self.running:
                        # Interrupt current task and smoothly redirect to the new spoken instruction!
                        self.stop_event.set()
                        self.root.after(350, lambda g=transcript: self._start_task(override_goal=g))
                    elif self.cfg.get("voice_auto_run", True):
                        self._start_task(override_goal=transcript)

                self.root.after(0, apply)
            except Exception as exc:
                self._log(f"Voice error: {exc}")
            finally:
                self._transcribing = False

        threading.Thread(target=worker, daemon=True).start()

    # --- Task Loop with Conversation Memory & Mouse Takeover ---
    def _start_task(self, override_goal: str | None = None) -> None:
        if self.running:
            return
        goal = (override_goal if override_goal is not None else self._get_prompt_text()).strip()
        if not goal:
            self._set_status("Click the blue orb to talk live, or type a command")
            return
        self.stop_event.clear()
        self.running = True
        self.action_btn.configure(text="■", bg=self.t["danger"], fg="#FFFFFF", activebackground="#FB7185")
        self.overlay.clear()
        threading.Thread(target=self._run_loop, args=(goal, self.mode), daemon=True).start()

    def _run_loop(self, goal: str, mode: str) -> None:
        history: list[str] = []
        max_steps = 1 if mode == "guide" else int(self.cfg.get("max_steps", 15))
        duration = SPEED_DURATIONS.get(self.cfg.get("mouse_speed", "Balanced"), 0.22)
        last_mouse_pos: tuple[int, int] | None = None
        convo_ctx = "\n".join(self._conversation_history[-6:]) or "None"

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
                user_prompt = (
                    f"Recent conversation:\n{convo_ctx}\n\n"
                    f"Current user request: {goal}\n"
                    f"Steps taken so far:\n" + ("\n".join(history[-6:]) or "None")
                )

                action_obj = call_vision_model(self.cfg, sys_prompt, user_prompt, img_b64)
                act = str(action_obj.get("action", "")).lower()
                note = action_obj.get("note") or action_obj.get("message") or action_obj.get("label") or act

                if self.stop_event.is_set():
                    break

                if act == "done":
                    msg = str(action_obj.get("message", "Done."))
                    self._conversation_history.append(f"User: {goal} -> OpenDive: {msg}")
                    self._log(f"OpenDive: {msg}")
                    if self.cfg.get("speak_replies", True):
                        speak_text_async(msg)
                    break

                if act == "annotate":
                    px, py = norm_to_screen(action_obj.get("x", 500), action_obj.get("y", 500), w, h)
                    label = str(action_obj.get("label") or note)
                    self.root.after(0, lambda x=px, y=py, l=label: self.overlay.show_annotation(x, y, l))
                    self._conversation_history.append(f"User: {goal} -> Highlighted: {label}")
                    self._log(f"Guide: {label}")
                    if self.cfg.get("speak_replies", True):
                        speak_text_async(str(action_obj.get("message") or label))
                    if mode == "guide":
                        break
                    history.append(f"Step {step}: annotated ({px},{py})")
                    continue

                if mode != "act":
                    self._log(f"Guide: {note}")
                    break

                import pyautogui
                pyautogui.FAILSAFE = True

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
                self.action_btn.configure(text="▶", bg=self.t["accent"], fg=self.t["accent_fg"], activebackground="#38BDF8")
            self.root.after(0, finish)

    # --- Settings Sheet ---
    def _open_settings(self) -> None:
        t = self.t
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} Settings")
        win.geometry("490x535")
        win.attributes("-topmost", True)
        win.configure(bg=t["pill_bg"])

        prov_var = tk.StringVar(value=self.cfg["provider"])
        key_var = tk.StringVar(value=self.cfg["api_key"])
        model_var = tk.StringVar(value=self.cfg["model"])
        url_var = tk.StringVar(value=self.cfg["base_url"])
        theme_var = tk.StringVar(value=self.cfg.get("theme", "Skydive Glass (Light)"))
        speed_var = tk.StringVar(value=self.cfg.get("mouse_speed", "Balanced"))
        auto_run_var = tk.BooleanVar(value=bool(self.cfg.get("voice_auto_run", True)))
        speak_var = tk.BooleanVar(value=bool(self.cfg.get("speak_replies", True)))
        takeover_var = tk.BooleanVar(value=bool(self.cfg.get("mouse_takeover", True)))
        autostart_var = tk.BooleanVar(value=bool(self.cfg.get("start_with_windows", False)))
        show_key_var = tk.BooleanVar(value=False)

        def lbl(text: str) -> None:
            tk.Label(win, text=text, bg=t["pill_bg"], fg=t["muted"], font=("Segoe UI", 8, "bold")).pack(
                anchor="w", padx=18, pady=(9, 2)
            )

        lbl("APPEARANCE")
        ttk.Combobox(win, textvariable=theme_var, values=list(SKYDIVE_THEMES.keys()), state="readonly").pack(fill="x", padx=18)

        lbl("AI PROVIDER")
        cb = ttk.Combobox(win, textvariable=prov_var, values=list(PROVIDERS.keys()), state="readonly")
        cb.pack(fill="x", padx=18)

        lbl("API KEY (LOCAL ONLY — BLANK FOR OLLAMA)")
        krow = tk.Frame(win, bg=t["pill_bg"])
        krow.pack(fill="x", padx=18)
        key_entry = tk.Entry(
            krow, textvariable=key_var, show="•",
            bg=t["surface"], fg=t["text"], insertbackground=t["accent"],
            relief="flat", highlightbackground=t["pill_border"], highlightthickness=1, font=("Segoe UI", 10),
        )
        key_entry.pack(side="left", fill="x", expand=True, ipady=4)

        tk.Checkbutton(
            krow, text="Show", variable=show_key_var,
            command=lambda: key_entry.configure(show="" if show_key_var.get() else "•"),
            bg=t["pill_bg"], fg=t["muted"], selectcolor=t["surface"],
            activebackground=t["pill_bg"], activeforeground=t["text"],
        ).pack(side="left", padx=(8, 0))

        lbl("MODEL")
        mrow = tk.Frame(win, bg=t["pill_bg"])
        mrow.pack(fill="x", padx=18)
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

        tk.Button(
            mrow, text="Detect", command=detect_models,
            bg=t["accent_soft"], fg=t["accent"], relief="flat", bd=0,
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
            bg=t["surface"], fg=t["text"], insertbackground=t["accent"],
            relief="flat", highlightbackground=t["pill_border"], highlightthickness=1, font=("Consolas", 9),
        ).pack(fill="x", padx=18, ipady=4)

        lbl("ACTION SPEED")
        ttk.Combobox(win, textvariable=speed_var, values=list(SPEED_DURATIONS.keys()), state="readonly").pack(fill="x", padx=18)

        for text, var in [
            ("Auto-run each spoken phrase in Live Voice", auto_run_var),
            ("Speak replies aloud (talk back and forth)", speak_var),
            ("Pause automatically if I move my mouse", takeover_var),
            ("Start with Windows (so Ctrl+Shift always wakes OpenDive)", autostart_var),
        ]:
            tk.Checkbutton(
                win, text=text, variable=var,
                bg=t["pill_bg"], fg=t["text"], selectcolor=t["surface"],
                activebackground=t["pill_bg"], activeforeground=t["accent"], font=("Segoe UI", 9),
            ).pack(anchor="w", padx=18, pady=(5, 0))

        def save() -> None:
            self.cfg.update({
                "provider": prov_var.get(),
                "api_key": key_var.get().strip(),
                "model": model_var.get().strip(),
                "base_url": url_var.get().strip(),
                "theme": theme_var.get(),
                "mouse_speed": speed_var.get(),
                "voice_auto_run": auto_run_var.get(),
                "speak_replies": speak_var.get(),
                "mouse_takeover": takeover_var.get(),
                "start_with_windows": autostart_var.get(),
            })
            save_config(self.cfg)
            set_windows_autostart(autostart_var.get())
            self._apply_theme()
            self._set_status(f"Saved  •  {self.cfg['model']}  •  Ctrl+Shift to wake")
            win.destroy()

        btns = tk.Frame(win, bg=t["pill_bg"])
        btns.pack(fill="x", padx=18, pady=12)
        tk.Button(
            btns, text="Save", command=save,
            bg=t["accent"], fg=t["accent_fg"], relief="flat", bd=0,
            font=("Segoe UI", 9, "bold"), padx=18, pady=6, cursor="hand2",
        ).pack(side="right")
        tk.Button(
            btns, text="Cancel", command=win.destroy,
            bg=t["surface"], fg=t["text"], relief="flat", bd=0,
            font=("Segoe UI", 9), padx=14, pady=6, cursor="hand2",
        ).pack(side="right", padx=8)


def main() -> None:
    root = tk.Tk()
    OpenDiveApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
