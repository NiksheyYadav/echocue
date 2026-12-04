import ctypes
import os
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

from audio_backends import CHUNK_S, NoLoopbackError, make_backend
from llm_client import SETTINGS_PATH
from platform_util import IS_LINUX, IS_MAC, IS_WIN

TARGET_SR = 16000
SILENCE_END_S = 0.45
MAX_SPEECH_S = 8.0
MIN_SPEECH_S = 0.35
PREROLL_CHUNKS = 9
LOUD_RMS = 0.01           # a device counts as "playing sound" above this level
HANDOFF_S = 1.0           # switch source only after the current one was quiet this long
POLL_S = 1.0              # how often to check for default-device changes
DEFER_REINIT_S = 2.5      # max time a reconnect waits for the speaker to stop talking

# ---------- audio helpers ----------
def to_16k_mono(raw: bytes, channels: int, sr: int) -> np.ndarray:
    a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        a = a[: len(a) // channels * channels].reshape(-1, channels).mean(axis=1)
    if sr == TARGET_SR or len(a) == 0:
        return a
    if sr % TARGET_SR == 0:
        f = sr // TARGET_SR
        return a[: len(a) // f * f].reshape(-1, f).mean(axis=1)
    n = int(len(a) * TARGET_SR / sr)
    return np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)


def short_name(name: str, n: int = 30) -> str:
    name = name.replace("[Loopback]", "").strip()
    return name if len(name) <= n else name[: n - 1] + "…"


# ---------- GPU (NVIDIA CUDA) auto-detect with a safe CPU fallback ----------
if IS_WIN:
    CUDA_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll", "cudnn64_9.dll")
else:
    CUDA_DLLS = ("libcublas.so.12", "libcublasLt.so.12", "libcudnn.so.9")
GPU_FLAG = SETTINGS_PATH.parent / "gpu_trying.flag"  # present while a GPU start is in progress (crash guard)


def cuda_dirs():
    exe_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    return [exe_dir / "cuda", SETTINGS_PATH.parent / "cuda"]


def add_cuda_paths():
    for p in cuda_dirs():
        if p.is_dir():
            try:
                os.add_dll_directory(str(p))
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = str(p) + os.pathsep + os.environ.get("PATH", "")


def cuda_libs_missing():
    """Name of the first CUDA library that can't be loaded, or None if all are present."""
    for dll in CUDA_DLLS:
        try:
            if IS_WIN:
                ctypes.WinDLL(dll, winmode=0)
            else:
                try:
                    ctypes.CDLL(dll)
                except OSError:  # not on the loader path: look in EchoCue's own cuda folders
                    for d in cuda_dirs():
                        if (d / dll).exists():
                            ctypes.CDLL(str(d / dll))
                            break
                    else:
                        raise
        except OSError:
            return dll
    return None


def cuda_device_count() -> int:
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


def pick_device(pref: str):
    """-> (device, compute_type, note). pref: 'auto' | 'gpu' | 'cpu'. GPU is preferred whenever it is usable."""
    if pref == "cpu" or IS_MAC:  # macOS has no CUDA: always CPU (Apple Silicon is fast enough for base.en)
        return "cpu", "int8", ""
    add_cuda_paths()
    if cuda_device_count() < 1:
        return "cpu", "int8", "No NVIDIA GPU found, using CPU" if pref == "gpu" else ""
    missing = cuda_libs_missing()
    if missing:
        return "cpu", "int8", f"NVIDIA GPU found but {missing} is missing, using CPU"
    if GPU_FLAG.exists() and pref != "gpu":
        return "cpu", "int8", "GPU failed to start last time, using CPU (choose GPU in Settings to retry)"
    try:
        import ctranslate2
        types = set(ctranslate2.get_supported_compute_types("cuda"))
    except Exception:
        types = set()
    ct = next((t for t in ("float16", "int8_float16", "int8") if t in types), "float16")
    return "cuda", ct, ""


def _warm_up(model):
    list(model.transcribe(np.zeros(TARGET_SR, np.float32), language="en", beam_size=1, vad_filter=False)[0])


def load_model(name: str, pref: str = "auto"):
    """Load faster-whisper on the best device. Returns (model, 'GPU'|'CPU', note). Never raises for GPU problems."""
    from faster_whisper import WhisperModel

    dev, ct, note = pick_device(pref)
    if dev == "cuda":
        try:
            GPU_FLAG.parent.mkdir(parents=True, exist_ok=True)
            GPU_FLAG.write_text("trying")  # if the process dies inside CUDA, next launch sees this and uses CPU
            model = WhisperModel(name, device="cuda", compute_type=ct, cpu_threads=4)
            _warm_up(model)  # cuBLAS/cuDNN usually load on first use, so fail here rather than mid-session
            GPU_FLAG.unlink(missing_ok=True)
            return model, "GPU", ""
        except Exception as e:
            GPU_FLAG.unlink(missing_ok=True)
            note = f"GPU failed ({str(e)[:70]}), using CPU"
    model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=4)
    _warm_up(model)
    return model, "CPU", note


class AudioSTT(QThread):
    transcript_ready = pyqtSignal(str, int)  # text, stt_ms
    status = pyqtSignal(str)                 # "ready" or a loading message
    source = pyqtSignal(str)                 # name of the device currently being heard
    device_ready = pyqtSignal(str, str)      # "GPU"/"CPU", note (why we fell back, if we did)
    error = pyqtSignal(str)

    def __init__(self, model_name="base.en", device_pref="auto", parent=None):
        super().__init__(parent)
        self._model_name = model_name
        self._device_pref = device_pref
        self._model = None
        self._reload = None
        self._reload_lock = threading.Lock()
        self._running = True
        self._listening = threading.Event()
        self._listening.set()
        self._q: queue.Queue = queue.Queue()
        self._be = make_backend(lambda idx, data: self._q.put((idx, data)))
        self._src = self._be.sources

    def set_listening(self, on: bool):
        if on:
            self._listening.set()
        else:
            self._listening.clear()

    def stop(self):
        self._running = False

    def request_model(self, name: str, device_pref: str):
        """Ask the audio thread to switch speech model / device (applied between chunks)."""
        with self._reload_lock:
            self._reload = (name, device_pref)

    # ---- device management: listen on EVERY output device, follow the one that is playing ----
    def _close_all(self):
        self._be.close()
        self._src = self._be.sources

    def _open_all(self):
        self._be.close()
        try:
            self._be.open()
        finally:
            self._src = self._be.sources
        while True:  # drop stale chunks from before the reconnect
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def _any_stream_dead(self):
        return self._be.any_dead()

    # ---- thread entry ----
    def run(self):
        try:
            self._be.check()
            from faster_whisper import WhisperModel  # noqa: F401  (fail early if the speech engine is broken)
        except Exception as e:
            self.error.emit(f"Missing dependency: {e}")
            return
        if not self._load(self._model_name, self._device_pref):
            return
        try:
            self._open_all()
            self.status.emit("ready")
            self._loop()
        except Exception as e:
            self.error.emit(str(e) if isinstance(e, NoLoopbackError) else f"Audio capture failed: {e}")
        finally:
            self._close_all()
    def _load(self, name, pref) -> bool:
        self.status.emit("Loading speech model (a new model downloads once, ~75-500 MB)...")
        try:
            self._model, label, note = load_model(name, pref)
        except Exception as e:
            self.error.emit(f"Could not load speech model '{name}': {e}")
            return False
        self._model_name, self._device_pref = name, pref
        self.device_ready.emit(label, note)
        return True

    def _loop(self, model=None):
        if model is not None:
            self._model = model
        preroll: deque = deque(maxlen=PREROLL_CHUNKS)
        buf: list = []
        speaking = False
        silence = length = 0.0
        noise = 0.003
        active = None
        last_ids = self._be.signature()
        last_poll = 0.0
        last_reopen = time.monotonic()
        pending_since = None

        while self._running:
            now = time.monotonic()

            # --- model / device switch requested from Settings ---
            with self._reload_lock:
                req, self._reload = self._reload, None
            if req is not None:
                if self._load(*req):
                    self.status.emit("ready")
                preroll.clear()
                buf, speaking, silence, length = [], False, 0.0, 0.0
                while True:  # drop audio that piled up while the model loaded
                    try:
                        self._q.get_nowait()
                    except queue.Empty:
                        break
                continue

            # --- notice device changes (earphones plugged in, Bluetooth call mode, default switched) ---
            if now - last_poll >= POLL_S:
                last_poll = now
                ids = self._be.signature()
                changed = self._any_stream_dead() or (ids is not None and ids != last_ids)
                if ids is None and self._be.refresh_s and now - last_reopen > self._be.refresh_s:  # no change feed: periodic refresh
                    changed = True
                if changed and pending_since is None:
                    pending_since = now
            if pending_since is not None and (not speaking or now - pending_since > DEFER_REINIT_S):
                try:
                    self._open_all()
                except Exception as e:
                    self.error.emit(f"Audio reconnect failed: {e}")
                    time.sleep(1.5)
                last_ids = self._be.signature()
                last_reopen = time.monotonic()
                pending_since = None
                preroll.clear()
                buf, speaking, silence, length = [], False, 0.0, 0.0
                active = None
                continue

            # --- next audio chunk ---
            try:
                idx, raw = self._q.get(timeout=0.2)
                src = self._src.get(idx)
                if src is None:
                    continue
                x = to_16k_mono(raw, src["ch"], src["sr"])
                dur = len(x) / TARGET_SR
                rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
                loud = rms > LOUD_RMS
                if loud:
                    src["last_loud"] = now
                cur = self._src.get(active)
                if active is None or cur is None:
                    if not loud:
                        continue
                    active = idx
                    self.source.emit(short_name(src["name"]))
                elif idx != active:
                    if loud and now - cur["last_loud"] > HANDOFF_S:  # current device went quiet: follow the new one
                        active = idx
                        preroll.clear()
                        buf, speaking, silence, length = [], False, 0.0, 0.0
                        self.source.emit(short_name(src["name"]))
                    else:
                        continue
            except queue.Empty:
                x, dur, rms = None, 0.2, 0.0

            if not self._listening.is_set():
                preroll.clear()
                buf, speaking, silence, length = [], False, 0.0, 0.0
                continue

            voiced = rms > max(0.008, noise * 3.0)

            if not speaking:
                if x is not None and len(x):
                    preroll.append(x)
                    if not voiced:
                        noise = 0.95 * noise + 0.05 * rms
                if voiced:
                    speaking = True
                    buf = list(preroll)
                    preroll.clear()
                    silence = 0.0
                    length = sum(len(b) for b in buf) / TARGET_SR
                continue

            if x is not None and len(x):
                buf.append(x)
            length += dur
            silence = 0.0 if voiced else silence + dur

            if silence >= SILENCE_END_S or length >= MAX_SPEECH_S:
                voiced_len = length - silence
                audio = np.concatenate(buf) if buf else np.zeros(0, np.float32)
                buf, speaking, silence, length = [], False, 0.0, 0.0
                if voiced_len >= MIN_SPEECH_S and len(audio):
                    self._transcribe(audio)

    def _transcribe(self, audio: np.ndarray):
        try:
            t0 = time.perf_counter()
            segs, _ = self._model.transcribe(
                audio, language="en", beam_size=1, vad_filter=True,
                condition_on_previous_text=False, without_timestamps=True,
            )
            text = " ".join(s.text.strip() for s in segs).strip()
            ms = int((time.perf_counter() - t0) * 1000)
        except Exception as e:
            self.error.emit(f"Transcription failed: {e}")
            return
        if any(c.isalnum() for c in text):
            self.transcript_ready.emit(text, ms)
