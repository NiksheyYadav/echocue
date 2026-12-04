"""Entry point for the packaged app: turns startup failures into a clear message instead of a cryptic traceback."""
import multiprocessing
import os
import sys
import traceback
from pathlib import Path

multiprocessing.freeze_support()  # frozen macOS/Windows apps re-run this script in every spawned child: stop that here

from platform_util import IS_MAC, IS_WIN, config_dir


def _log_path() -> Path:
    base = config_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / "crash.log"


def _fatal(title: str, text: str, detail: str) -> None:
    try:
        _log_path().write_text(detail, encoding="utf-8")
    except Exception:
        pass
    print(f"{title}\n{text}\n{detail}", file=sys.stderr)
    if IS_WIN:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)  # MB_ICONERROR
        except Exception:
            pass
    elif IS_MAC:
        try:
            import subprocess

            safe = text.replace("\\", "\\\\").replace('"', "'")
            subprocess.run(["osascript", "-e", f'display alert "{title}" message "{safe}" as critical'], timeout=60)
        except Exception:
            pass
    sys.exit(1)


def _diagnose(err: BaseException) -> str:
    lines = [f"EchoCue could not start.\n\n{type(err).__name__}: {err}\n"]
    if IS_WIN:
        if getattr(sys, "frozen", False):
            internal = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent / "_internal"))
            core = internal / "PyQt6" / "QtCore.pyd"
            if not core.exists():
                lines.append(
                    "Found the cause: the file PyQt6\\QtCore.pyd is MISSING from the EchoCue folder. "
                    "Antivirus (Windows Security) or an incomplete unzip removed it.\n"
                    "Fix: open Windows Security > Virus & threat protection > Protection history, restore/allow the "
                    "EchoCue files, then delete the EchoCue folder and unzip the download again (extract ALL files, "
                    "and keep EchoCue.exe next to its _internal folder).\n"
                )
            else:
                lines.append("The EchoCue files look complete, so a Windows component is probably missing.\n")
        try:
            build = sys.getwindowsversion().build
            if build < 17763:
                lines.append(f"Your Windows build ({build}) is older than Windows 10 version 1809, which EchoCue needs.\n")
        except Exception:
            pass
        lines.append(
            "Also try installing the Microsoft Visual C++ Redistributable (x64):\nhttps://aka.ms/vs/17/release/vc_redist.x64.exe\n"
        )
    elif IS_MAC:
        lines.append(
            "If macOS says the app is damaged or from an unidentified developer, run this in Terminal once:\n"
            "xattr -dr com.apple.quarantine /Applications/EchoCue.app\n"
        )
    else:
        lines.append(
            "On Linux, Qt needs a few system libraries. On Debian/Ubuntu: "
            "sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libpulse0\n"
        )
    lines.append(f"Details were saved to:\n{_log_path()}")
    return "\n".join(lines)


try:
    import main as app_main
except Exception as e:  # Qt/DLL/import problems on this PC
    _fatal("EchoCue can't start", _diagnose(e), traceback.format_exc())

if "--selftest" in sys.argv:
    sys.exit(app_main.selftest())

try:
    app_main.main()
except SystemExit:
    raise
except Exception as e:
    _fatal("EchoCue stopped unexpectedly", f"EchoCue hit an error:\n\n{type(e).__name__}: {e}\n\nDetails saved to:\n{_log_path()}", traceback.format_exc())
