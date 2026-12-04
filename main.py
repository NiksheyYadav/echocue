import os
import sys

# Windowed (no-console) builds have no stdout/stderr; libraries that print would crash.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

from pathlib import Path

from platform_util import IS_MAC

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from audio_stt import GPU_FLAG, AudioSTT
from llm_client import (
    LLMWorker, load_settings, resolve_api_key, resolve_model, resolve_stt_model, save_settings,
)
from overlay import Overlay

def hotkeys_enabled() -> bool:
    """Global hotkeys everywhere except macOS, where they need Input Monitoring permission and have crashed some
    builds. On macOS use the tray icon and the on-screen buttons, or set ECHOCUE_HOTKEYS=1 to try them."""
    if IS_MAC:
        return os.environ.get("ECHOCUE_HOTKEYS") == "1"
    return os.environ.get("ECHOCUE_HOTKEYS") != "0"


HELP = (
    "**EchoCue**\n\n"
    "Listens to the other person through your speakers (meeting, call, practice audio). "
    "It is transcribed locally and an answer streams here.\n\n"
    + (
        "- `Ctrl+Shift+Space` pause/resume listening\n"
        "- `Ctrl+Shift+H` show/hide overlay\n"
        "- `Ctrl+Shift+A` generate answer now\n"
        "- `Ctrl+Shift+X` clear"
        if hotkeys_enabled()
        else "- Use the buttons below, or the EchoCue icon in the menu bar, to pause, hide and clear."
    )
)


class Hotkeys(QObject):
    toggle_listen = pyqtSignal()
    toggle_overlay = pyqtSignal()
    ask = pyqtSignal()
    clear = pyqtSignal()

    def start(self):
        self._l = None
        if not hotkeys_enabled():
            return
        try:  # pynput can't hook the keyboard on Wayland or without permission: keep running without hotkeys
            from pynput import keyboard

            self._l = keyboard.GlobalHotKeys({
                "<ctrl>+<shift>+<space>": self.toggle_listen.emit,
                "<ctrl>+<shift>+h": self.toggle_overlay.emit,
                "<ctrl>+<shift>+a": self.ask.emit,
                "<ctrl>+<shift>+x": self.clear.emit,
            })
            self._l.start()
        except Exception:
            self._l = None

    def stop(self):
        if getattr(self, "_l", None):
            try:
                self._l.stop()
            except Exception:
                pass


class Controller(QObject):
    def __init__(self, ov: Overlay):
        super().__init__()
        self.ov = ov
        self.settings = load_settings()
        self.transcript = ""
        self.buffer = ""
        self.listening = True
        self.source = ""
        self.device_label = ""
        self.note = ""
        self.worker = None
        self._old = []

        ov.set_context(self.settings.get("context", ""))
        ov.set_auto(self.settings.get("auto", True))
        ov.set_model(resolve_model(self.settings))
        ov.set_stt_model(resolve_stt_model(self.settings))
        ov.set_device(self.settings.get("device", "auto"))
        ov.set_answer(HELP)
        if resolve_api_key(self.settings):
            ov.set_key_state("API key saved. Paste a new one to replace it.")
        else:
            ov.set_key_state("No API key yet - paste it above and press Save && use.")
            ov.open_setup()

        ov.listen_toggled.connect(self.toggle_listen)
        ov.ask_clicked.connect(self.ask)
        ov.clear_clicked.connect(self.clear)
        ov.settings_saved.connect(self.save_key)

        self.stt = AudioSTT(resolve_stt_model(self.settings), self.settings.get("device", "auto"))
        self.stt.device_ready.connect(self.on_device)
        self.stt.transcript_ready.connect(self.on_transcript)
        self.stt.status.connect(self.on_stt_status)
        self.stt.source.connect(self.on_source)
        self.stt.error.connect(self.on_stt_error)

    def start(self):
        self.stt.start()

    # ---- helpers ----
    def idle_status(self):
        if self.listening:
            self.ov.set_status("Listening", " · ".join(p for p in (self.source, self.device_label) if p))
        else:
            self.ov.set_status("Paused")

    def on_device(self, label, note):
        self.device_label, self.note = label, note
        self.idle_status()

    def on_source(self, name):
        self.source = name
        if not (self.worker and self.worker.isRunning()):
            self.idle_status()

    def retire_worker(self):
        w, self.worker = self.worker, None
        if w is not None:
            w.cancel()
            for s in (w.token_received, w.response_done, w.error):
                try:
                    s.disconnect()
                except TypeError:
                    pass
            self._old.append(w)
        self._old = [o for o in self._old if o.isRunning()]
        if w is not None and w.isRunning() and w not in self._old:
            self._old.append(w)

    # ---- STT ----
    def on_stt_status(self, s):
        if s == "ready":
            self.ov.set_heard(self.note, note=True)  # shows why we fell back to CPU, if we did
            self.idle_status()
        else:
            self.ov.set_status("Loading", "speech model")
            self.ov.set_heard(s, note=True)

    def on_stt_error(self, msg):
        self.ov.set_status("Error", "audio")
        self.ov.set_answer(f"**Error:** {msg}")

    def on_transcript(self, text, stt_ms):
        self.transcript = (self.transcript + " " + text).strip()[-2000:]
        self.ov.set_heard(text)
        self.ov.set_latency(stt=stt_ms)
        if self.ov.auto_enabled():
            self.ask()

    # ---- LLM ----
    def ask(self):
        if not self.transcript.strip():
            self.ov.set_answer("*No transcript yet. Play a question through your speakers first.*")
            return
        key = resolve_api_key(self.settings)
        if not key:
            self.ov.open_setup()
            self.ov.set_answer("**Add your NVIDIA API key first.** Follow the Setup steps above, then press Save && use.")
            return
        self.retire_worker()
        self.buffer = ""
        self.ov.clear_answer()
        self.ov.reset_llm_latency()
        self.ov.set_status("Thinking")
        w = LLMWorker(key, resolve_model(self.settings), self.ov.context_text(), self.transcript[-600:])
        w.token_received.connect(self.on_token)
        w.response_done.connect(self.on_done)
        w.error.connect(self.on_llm_error)
        self.worker = w
        w.start()

    def on_token(self, tok):
        self.buffer += tok
        if self.buffer.strip() == "[WAITING]":
            return
        self.ov.append_token(tok)

    def on_done(self, ttft, total):
        self.ov.flush()
        self.ov.set_latency(ttft=ttft, total=total)
        if self.buffer.strip() == "[WAITING]":
            self.ov.set_answer("*Waiting for a clear question...*")
        self.idle_status()

    def on_llm_error(self, msg):
        self.ov.set_status("Error", "LLM")
        self.ov.set_answer(f"**Error:** {msg}")

    # ---- actions ----
    def toggle_listen(self):
        self.listening = not self.listening
        self.stt.set_listening(self.listening)
        self.ov.set_listening_button(self.listening)
        if not (self.worker and self.worker.isRunning()):
            self.idle_status()

    def clear(self):
        self.retire_worker()
        self.transcript = ""
        self.buffer = ""
        self.ov.clear_answer()
        self.ov.set_heard("")
        self.ov.set_answer(HELP)
        self.idle_status()

    def save_key(self, key, model, stt_model, device):
        if key:  # a blank key field keeps the saved key
            self.settings["api_key"] = key
        if model:
            self.settings["model"] = model
        speech_changed = False
        if stt_model and stt_model != resolve_stt_model(self.settings):
            self.settings["stt_model"] = stt_model
            speech_changed = True
        if device and device != self.settings.get("device", "auto"):
            self.settings["device"] = device
            speech_changed = True
        if device == "gpu":
            GPU_FLAG.unlink(missing_ok=True)  # user explicitly asked to retry the GPU
            speech_changed = True
        self.persist()
        self.ov.key_edit.clear()
        self.ov.set_key_state(f"Saved. Answers: {resolve_model(self.settings)}")
        if speech_changed:
            self.ov.set_answer("**Settings saved.** Switching the speech model... (a new model downloads once)")
            self.stt.request_model(resolve_stt_model(self.settings), self.settings.get("device", "auto"))
        else:
            self.ov.set_answer("**Settings saved.** Play a question or press Ask Now.")

    def persist(self):
        self.settings["context"] = self.ov.context_text()
        self.settings["auto"] = self.ov.auto_enabled()
        try:
            save_settings(self.settings)
        except OSError:
            pass

    def shutdown(self):
        self.persist()
        self.retire_worker()
        self.stt.stop()
        self.stt.wait(4000)
        for w in self._old:
            w.wait(2000)


def resource_path(rel: str) -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return str(base / rel)


def selftest() -> int:
    """Used by CI on the packaged app: build the UI offscreen, check the audio library, run the speech engine once."""
    out = os.environ.get("ECHOCUE_SELFTEST_OUT")
    import faulthandler

    faulthandler.dump_traceback_later(240, exit=True)  # a hang prints where it is stuck instead of waiting forever

    def say(msg):
        print(msg, flush=True)
        if out:
            with open(out, "a", encoding="utf-8") as f:
                f.write(msg + "\n")

    try:
        import numpy as np

        app = QApplication(sys.argv)
        ov = Overlay()
        ov.show()
        app.processEvents()
        say("ui: ok")

        from audio_backends import NoLoopbackError, make_backend

        be = make_backend(lambda i, d: None)
        be.check()
        say("audio library: ok")
        try:
            be.open()
            say("audio sources: " + ", ".join(s["name"] for s in be.sources.values()))
        except NoLoopbackError as e:
            say("audio sources: none found (" + str(e).splitlines()[0] + ")")  # expected on a CI machine
        finally:
            be.close()
        try:
            from pynput import keyboard  # noqa: F401
            say("hotkey library: ok")
        except Exception as e:
            say(f"hotkey library: unavailable here ({type(e).__name__})")

        from audio_stt import TARGET_SR, load_model

        model, label, _ = load_model("tiny.en", "cpu")
        list(model.transcribe(np.zeros(TARGET_SR * 2, np.float32), language="en", beam_size=1)[0])
        say(f"speech engine: ok ({label})")
        import av  # noqa: F401
        import onnxruntime  # noqa: F401
        say("SELFTEST OK")
        return 0
    except Exception as e:
        import traceback

        say("SELFTEST FAILED: " + repr(e))
        say(traceback.format_exc())
        return 1


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("EchoCue")
    icon = QIcon(resource_path("assets/icon.png"))
    app.setWindowIcon(icon)
    ov = Overlay()
    if IS_MAC:  # Qt "Tool" windows vanish on macOS when the app isn't frontmost; the overlay must stay visible
        ov.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
    ctl = Controller(ov)

    hk = Hotkeys()
    hk.toggle_listen.connect(ctl.toggle_listen)
    hk.ask.connect(ctl.ask)
    hk.clear.connect(ctl.clear)

    def toggle_overlay():
        if ov.isVisible():
            ov.hide()
        else:
            ov.show()
            ov.raise_()

    hk.toggle_overlay.connect(toggle_overlay)
    ov.quit_requested.connect(app.quit)

    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("EchoCue")
    menu = QMenu()
    act_show = QAction("Show / hide overlay", menu)
    act_show.triggered.connect(toggle_overlay)
    act_pause = QAction("Pause / resume listening", menu)
    act_pause.triggered.connect(ctl.toggle_listen)
    act_quit = QAction("Quit EchoCue", menu)
    act_quit.triggered.connect(app.quit)
    for a in (act_show, act_pause, act_quit):
        menu.addAction(a)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda r: toggle_overlay() if r == QSystemTrayIcon.ActivationReason.Trigger else None
    )
    tray.show()
    app._keep = (tray, menu, act_show, act_pause, act_quit)
    app.aboutToQuit.connect(lambda: (hk.stop(), ctl.shutdown()))

    ov.show()
    hk.start()
    ctl.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
