"""System-audio ("what is my PC playing?") capture, one backend per OS.

Every backend pushes raw 16-bit PCM chunks into a callback as push(source_id, bytes) and fills
`self.sources[source_id] = {"ch", "sr", "name", "last_loud"}`. AudioSTT does the rest (VAD, Whisper, following the
loudest source).

- Windows: WASAPI loopback of every output device (pyaudiowpatch). Device changes come from Core Audio.
- Linux:   the "monitor" source of every PulseAudio / PipeWire output (soundcard).
- macOS:   macOS cannot record system audio without a helper, so EchoCue listens to a virtual loopback input
           such as BlackHole (sounddevice). It never falls back to the microphone.
"""
import ctypes
import threading
import uuid

import numpy as np

from platform_util import IS_MAC, IS_WIN

CHUNK_S = 0.03


class NoLoopbackError(RuntimeError):
    """No usable system-audio source; the message tells the user how to fix it."""


class LoopbackBackend:
    refresh_s = 10.0  # when signature() is None, reopen everything this often (None = never)

    def __init__(self, push):
        self._push = push
        self.sources = {}

    def check(self):
        """Import the capture library; raises ImportError if it is missing."""

    def open(self):
        raise NotImplementedError

    def close(self):
        self.sources = {}

    def any_dead(self) -> bool:
        return False

    def signature(self):
        """Something that changes when the output devices change, or None if unknown."""
        return None


# ---------------------------------------------------------------- Windows
class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


def _guid(s: str) -> _GUID:
    u = uuid.UUID(s)
    return _GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))


_com_ready = threading.local()


def _vcall(obj, idx, argtypes, *args):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[idx])
    return fn(obj, *args)


def default_endpoint_ids():
    """Windows Core Audio: IDs of the default playback device (console) and default communications device.
    Returns None if Core Audio can't be queried. Cheap enough to poll every second."""
    try:
        clsid_enum = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
        iid_enum = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
        ole32 = ctypes.windll.ole32
        if not getattr(_com_ready, "ok", False):
            ole32.CoInitializeEx(None, 0)
            _com_ready.ok = True
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        enum = ctypes.c_void_p()
        if ole32.CoCreateInstance(ctypes.byref(clsid_enum), None, 23, ctypes.byref(iid_enum), ctypes.byref(enum)) != 0:
            return None
        ids = []
        try:
            for role in (0, 2):  # eConsole, eCommunications
                dev = ctypes.c_void_p()
                hr = _vcall(enum, 4, (ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)), 0, role, ctypes.byref(dev))
                if hr != 0 or not dev:
                    ids.append(None)
                    continue
                try:
                    pid = ctypes.c_void_p()
                    hr = _vcall(dev, 5, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(pid))
                    if hr == 0 and pid.value:
                        ids.append(ctypes.wstring_at(pid.value))
                        ole32.CoTaskMemFree(pid)
                    else:
                        ids.append(None)
                finally:
                    _vcall(dev, 2, ())
        finally:
            _vcall(enum, 2, ())
        return tuple(ids)
    except Exception:
        return None


class WindowsBackend(LoopbackBackend):
    refresh_s = 10.0

    def __init__(self, push):
        super().__init__(push)
        self._pa = None
        self._pyaudio = None
        self._streams = {}

    def check(self):
        import pyaudiowpatch as pyaudio

        self._pyaudio = pyaudio

    def close(self):
        for s in self._streams.values():
            try:
                s.stop_stream()
                s.close()
            except Exception:
                pass
        self._streams = {}
        self.sources = {}
        if self._pa is not None:
            try:
                self._pa.terminate()  # lets PortAudio rediscover newly plugged devices next time
            except Exception:
                pass
            self._pa = None

    def open(self):
        self.close()
        pyaudio = self._pyaudio
        pa = pyaudio.PyAudio()
        self._pa = pa
        for dev in list(pa.get_loopback_device_info_generator()):
            try:
                ch, sr, idx = int(dev["maxInputChannels"]), int(dev["defaultSampleRate"]), int(dev["index"])
                if ch < 1:
                    continue

                def cb(in_data, frame_count, time_info, status_flags, _idx=idx):
                    self._push(_idx, in_data)
                    return (None, pyaudio.paContinue)

                stream = pa.open(
                    format=pyaudio.paInt16, channels=ch, rate=sr, input=True, input_device_index=idx,
                    frames_per_buffer=int(sr * CHUNK_S), stream_callback=cb,
                )
                stream.start_stream()
                self._streams[idx] = stream
                self.sources[idx] = {"ch": ch, "sr": sr, "name": dev["name"], "last_loud": 0.0}
            except Exception:
                continue  # device busy/unavailable: skip it, keep the others
        if not self.sources:
            raise NoLoopbackError("No audio output device found. Connect speakers or headphones and restart.")

    def any_dead(self):
        for s in self._streams.values():
            try:
                if not s.is_active():
                    return True
            except Exception:
                return True
        return False

    def signature(self):
        return default_endpoint_ids()


# ---------------------------------------------------------------- macOS
MAC_HINTS = ("blackhole", "soundflower", "loopback audio", "ground control", "background music")
MAC_SETUP = (
    "macOS does not let apps record system audio directly, so EchoCue listens to a free virtual device.\n"
    "1. Install BlackHole 2ch (existential.audio/blackhole, or: brew install blackhole-2ch).\n"
    "2. Open Audio MIDI Setup > + > Create Multi-Output Device. Tick your speakers/headphones and BlackHole 2ch.\n"
    "3. In System Settings > Sound, choose that Multi-Output Device as the output.\n"
    "4. Restart EchoCue and allow microphone access when macOS asks (BlackHole shows up as an input)."
)


class MacBackend(LoopbackBackend):
    refresh_s = 30.0

    def __init__(self, push):
        super().__init__(push)
        self._sd = None
        self._streams = {}

    def check(self):
        import sounddevice as sd

        self._sd = sd

    def close(self):
        for s in self._streams.values():
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self._streams = {}
        self.sources = {}

    def open(self):
        self.close()
        sd = self._sd
        try:  # PortAudio only sees devices that existed when it was initialised; refresh it
            sd._terminate()
            sd._initialize()
        except Exception:
            pass
        for idx, d in enumerate(sd.query_devices()):
            name = str(d["name"])
            if int(d["max_input_channels"]) < 1 or not any(h in name.lower() for h in MAC_HINTS):
                continue
            try:
                ch = min(int(d["max_input_channels"]), 2)
                sr = int(d["default_samplerate"])

                def cb(indata, frames, time_info, status, _idx=idx):
                    self._push(_idx, indata.tobytes())

                stream = sd.InputStream(
                    device=idx, channels=ch, samplerate=sr, dtype="int16",
                    blocksize=int(sr * CHUNK_S), callback=cb,
                )
                stream.start()
                self._streams[idx] = stream
                self.sources[idx] = {"ch": ch, "sr": sr, "name": name, "last_loud": 0.0}
            except Exception:
                continue
        if not self.sources:
            raise NoLoopbackError("No loopback device found.\n\n" + MAC_SETUP)

    def any_dead(self):
        for s in self._streams.values():
            try:
                if not s.active:
                    return True
            except Exception:
                return True
        return False


# ---------------------------------------------------------------- Linux
LINUX_SETUP = (
    "EchoCue records the 'monitor' of your sound output through PulseAudio or PipeWire (pipewire-pulse).\n"
    "Install/start one of them (most desktop distros already have it), make sure sound plays, then restart EchoCue.\n"
    "Debian/Ubuntu: sudo apt install pulseaudio-utils libpulse0   |   check with: pactl list short sources"
)


def _is_monitor(m) -> bool:
    return bool(getattr(m, "isloopback", False)) or str(getattr(m, "id", "")).endswith(".monitor") \
        or "monitor" in str(getattr(m, "name", "")).lower()


class LinuxBackend(LoopbackBackend):
    refresh_s = 10.0

    def __init__(self, push):
        super().__init__(push)
        self._sc = None
        self._threads = {}
        self._stop = threading.Event()
        self._dead = set()

    def check(self):
        try:
            import soundcard as sc
        except Exception as e:  # soundcard loads libpulse at import time
            raise ImportError(f"{e}\n\n{LINUX_SETUP}")
        self._sc = sc

    def close(self):
        self._stop.set()
        for t in self._threads.values():
            t.join(timeout=1.5)
        self._threads = {}
        self.sources = {}
        self._dead = set()
        self._stop = threading.Event()

    def _record(self, idx, mic, sr, ch, stop):
        n = int(sr * CHUNK_S)
        try:
            with mic.recorder(samplerate=sr, channels=ch, blocksize=n) as rec:
                while not stop.is_set():
                    data = rec.record(numframes=n)  # float32, shape (n, ch)
                    self._push(idx, (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2").tobytes())
        except Exception:
            self._dead.add(idx)

    def open(self):
        self.close()
        sc = self._sc
        try:
            mics = [m for m in sc.all_microphones(include_loopback=True) if _is_monitor(m)]
        except Exception as e:
            raise NoLoopbackError(f"Could not talk to PulseAudio/PipeWire: {e}\n\n{LINUX_SETUP}")
        for idx, m in enumerate(mics):
            sr, ch = 48000, 2
            t = threading.Thread(target=self._record, args=(idx, m, sr, ch, self._stop), daemon=True)
            self.sources[idx] = {"ch": ch, "sr": sr, "name": str(m.name), "last_loud": 0.0}
            self._threads[idx] = t
            t.start()
        if not self.sources:
            raise NoLoopbackError("No audio output (monitor) source found.\n\n" + LINUX_SETUP)

    def any_dead(self):
        return bool(self._dead) or any(not t.is_alive() for t in self._threads.values())

    def signature(self):
        sc = self._sc
        try:
            mons = tuple(sorted(str(m.id) for m in sc.all_microphones(include_loopback=True) if _is_monitor(m)))
            return (mons, str(sc.default_speaker().id))
        except Exception:
            return None


def make_backend(push) -> LoopbackBackend:
    if IS_WIN:
        return WindowsBackend(push)
    if IS_MAC:
        return MacBackend(push)
    return LinuxBackend(push)
