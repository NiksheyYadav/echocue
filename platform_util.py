"""Small cross-platform helpers: where settings live, and which OS we are on."""
import os
import sys
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def config_dir() -> Path:
    """Per-user settings folder. On Windows this is exactly %APPDATA%\\EchoCue (existing users keep their key)."""
    if IS_WIN:
        return Path(os.getenv("APPDATA", str(Path.home()))) / "EchoCue"
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "EchoCue"
    return Path(os.getenv("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "EchoCue"


def os_label() -> str:
    return "Windows" if IS_WIN else "macOS" if IS_MAC else "Linux"
