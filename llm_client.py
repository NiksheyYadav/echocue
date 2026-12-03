import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from PyQt6.QtCore import QThread, pyqtSignal

APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
load_dotenv(APP_DIR / ".env")

BASE_URL = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
DEFAULT_MODEL = "meta/llama-3.1-8b-instruct"
SETTINGS_PATH = Path(os.getenv("APPDATA", str(Path.home()))) / "EchoCue" / "settings.json"

SYSTEM_PROMPT = """You are a real-time interview practice coach. Write model answers in first person ('I') so the user can study, rehearse and adapt them naturally.
Meeting/Candidate Context: {meeting_context}

Detect the question type from the transcript and apply the exact framework below:
1. INTRODUCTION ('Tell me about yourself' / background): Use Present-Past-Future in 3 crisp bullets (Current focus -> Key past project/impact -> Why this role).
2. BEHAVIORAL ('Tell me about a time...' / conflict / failure / leadership): Use STAR in 4 short bullets:
   - S (Situation): 1 line context
   - T (Task): 1 line goal
   - A (Action): 2 lines on what I specifically did
   - R (Result): 1 line outcome/metric
3. CODING / DSA: Give Optimal Approach (2 lines), Time & Space Complexity (1 line), and clean Python code.
4. TECHNICAL / CONCEPTUAL: 1-line clear definition + 1 real-world example or trade-off.
5. WEAKNESS / SITUATIONAL: State a real minor gap + concrete steps I am taking to fix it.

STRICT RULES:
- Max 4-5 concise bullet points total. Zero intros ('Sure!', 'Here is...'), zero filler, no long paragraphs.
- Anchor answers to the Meeting/Candidate Context whenever relevant.
- If the transcript has no clear question yet, reply ONLY with: [WAITING]"""


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(data: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def resolve_api_key(settings: dict) -> str:
    return (settings.get("api_key") or os.getenv("NVIDIA_API_KEY") or "").strip()


def resolve_model(settings: dict) -> str:
    return (settings.get("model") or os.getenv("NVIDIA_MODEL") or DEFAULT_MODEL).strip()


def resolve_stt_model(settings: dict) -> str:
    return (settings.get("stt_model") or os.getenv("STT_MODEL") or "base.en").strip()


def friendly_error(e: Exception) -> str:
    import openai

    if isinstance(e, openai.AuthenticationError):
        return "Invalid or unauthorized API key (401). Check the key in Settings."
    if isinstance(e, openai.PermissionDeniedError):
        return "API key lacks access to this model (403). Try another model in Settings."
    if isinstance(e, openai.NotFoundError):
        return "Model not found (404). Check the model name in Settings."
    if isinstance(e, openai.RateLimitError):
        return "Rate limited (429). Wait a moment and retry."
    if isinstance(e, openai.APIConnectionError):
        return "Cannot reach NVIDIA NIM. Check your internet connection."
    return f"LLM error: {e}"


def stream_chat(api_key, model, meeting_context, transcript, on_token=None, cancelled=lambda: False):
    """Stream one completion. Returns (ttft_ms, total_ms, full_text)."""
    client = OpenAI(base_url=BASE_URL, api_key=api_key, timeout=30.0, max_retries=0)
    system = SYSTEM_PROMPT.replace("{meeting_context}", meeting_context.strip() or "(none provided)")
    user = "Transcript (most recent):\n" + transcript[-600:]
    t0 = time.perf_counter()
    ttft = None
    parts = []
    stream = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        stream=True, temperature=0.3, max_tokens=350,
    )
    try:
        for chunk in stream:
            if cancelled():
                break
            if not chunk.choices:
                continue
            tok = chunk.choices[0].delta.content
            if not tok:
                continue
            if ttft is None:
                ttft = int((time.perf_counter() - t0) * 1000)
            parts.append(tok)
            if on_token:
                on_token(tok)
    finally:
        try:
            stream.close()
        except Exception:
            pass
    total = int((time.perf_counter() - t0) * 1000)
    return (total if ttft is None else ttft), total, "".join(parts)


class LLMWorker(QThread):
    token_received = pyqtSignal(str)
    response_done = pyqtSignal(int, int)  # ttft_ms, total_ms
    error = pyqtSignal(str)

    def __init__(self, api_key, model, meeting_context, transcript, parent=None):
        super().__init__(parent)
        self._args = (api_key, model, meeting_context, transcript)
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            ttft, total, _ = stream_chat(
                *self._args, on_token=self.token_received.emit, cancelled=lambda: self._cancel
            )
            if not self._cancel:
                self.response_done.emit(ttft, total)
        except Exception as e:
            if not self._cancel:
                self.error.emit(friendly_error(e))
