import queue
import threading
import time
from collections import deque

import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

TARGET_SR = 16000
SILENCE_END_S = 0.45
MAX_SPEECH_S = 8.0
MIN_SPEECH_S = 0.35
CHUNK_S = 0.03
PREROLL_CHUNKS = 9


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


def find_loopback(pa, pyaudio):
    wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    spk = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
    if spk.get("isLoopbackDevice"):
        return spk
    for lb in pa.get_loopback_device_info_generator():
        if spk["name"] in lb["name"]:
            return lb
    raise RuntimeError(f"No WASAPI loopback device found for '{spk['name']}'")


class AudioSTT(QThread):
    transcript_ready = pyqtSignal(str, int)  # text, stt_ms
    status = pyqtSignal(str)  # "ready" or a loading message
    error = pyqtSignal(str)

    def __init__(self, model_name="base.en", parent=None):
        super().__init__(parent)
        self._model_name = model_name
        self._running = True
        self._listening = threading.Event()
        self._listening.set()

    def set_listening(self, on: bool):
        if on:
            self._listening.set()
        else:
            self._listening.clear()

    def stop(self):
        self._running = False

    def run(self):
        try:
            import pyaudiowpatch as pyaudio
            from faster_whisper import WhisperModel
        except Exception as e:
            self.error.emit(f"Missing dependency: {e}")
            return
        self.status.emit("Loading speech model (first run downloads ~150 MB)...")
        try:
            model = WhisperModel(self._model_name, device="cpu", compute_type="int8", cpu_threads=4)
        except Exception as e:
            self.error.emit(f"Could not load Whisper model: {e}")
            return

        pa = pyaudio.PyAudio()
        stream = None
        try:
            dev = find_loopback(pa, pyaudio)
            ch = int(dev["maxInputChannels"])
            sr = int(dev["defaultSampleRate"])
            q: queue.Queue = queue.Queue()

            def cb(in_data, frame_count, time_info, status_flags):
                q.put(in_data)
                return (None, pyaudio.paContinue)

            stream = pa.open(
                format=pyaudio.paInt16, channels=ch, rate=sr, input=True,
                input_device_index=int(dev["index"]),
                frames_per_buffer=int(sr * CHUNK_S), stream_callback=cb,
            )
            stream.start_stream()
            self.status.emit("ready")
            self._loop(q, ch, sr, model)
        except Exception as e:
            self.error.emit(f"Audio capture failed: {e}")
        finally:
            try:
                if stream is not None:
                    stream.stop_stream()
                    stream.close()
            except Exception:
                pass
            pa.terminate()

    def _loop(self, q, ch, sr, model):
        preroll: deque = deque(maxlen=PREROLL_CHUNKS)
        buf: list = []
        speaking = False
        silence = 0.0
        length = 0.0
        noise = 0.003

        while self._running:
            try:
                x = to_16k_mono(q.get(timeout=0.2), ch, sr)
                dur = len(x) / TARGET_SR
                rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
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
                    self._transcribe(model, audio)

    def _transcribe(self, model, audio: np.ndarray):
        try:
            t0 = time.perf_counter()
            segs, _ = model.transcribe(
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
