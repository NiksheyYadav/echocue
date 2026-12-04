# EchoCue

Hears them. Writes your answer. A small always-on-top overlay for **Windows, macOS and Linux** that listens to what your computer plays (the other person on a call or practice session), transcribes it locally with faster-whisper, and streams an answer from an NVIDIA NIM model.

**Download:** see the [latest release](../../releases/latest) or the project site. macOS and Linux builds are **beta**.

| OS | File | Notes |
|---|---|---|
| Windows 10/11 | `EchoCue-Windows.zip` | WASAPI loopback of every output device; follows earphones and Bluetooth. |
| macOS (Apple Silicon / Intel) | `EchoCue-macOS-arm64.zip`, `EchoCue-macOS-x64.zip` | Needs the free [BlackHole 2ch](https://existential.audio/blackhole/) driver plus a Multi-Output Device (macOS cannot record system audio directly). Unsigned: allow it in Privacy & Security, or `xattr -dr com.apple.quarantine /Applications/EchoCue.app`. Global hotkeys are off by default (set `ECHOCUE_HOTKEYS=1` to try). |
| Linux (x64 / arm64) | `EchoCue-Linux-x64.tar.gz`, `EchoCue-Linux-arm64.tar.gz` | Records the PulseAudio/PipeWire monitor of your outputs. `tar xzf` then `./EchoCue/install.sh`. Hotkeys need X11. On Debian/Ubuntu: `sudo apt install libxcb-cursor0 libpulse0`. |

Settings are stored in `%APPDATA%\EchoCue` (Windows), `~/Library/Application Support/EchoCue` (macOS) or `~/.config/EchoCue` (Linux).

## Run from source
```bash
pip install -r requirements.txt     # picks the right audio library for your OS
python main.py
```
Paste your own NVIDIA API key in the app (Setup button shows how to get one at https://build.nvidia.com/settings/api-keys), or copy `.env.example` to `.env`.

## Build
```powershell
.\build.ps1          # Windows -> dist\EchoCue-Windows.zip
```
```bash
./build.sh           # macOS or Linux (run on that OS) -> dist/EchoCue-macOS-<arch>.zip or dist/EchoCue-Linux-<arch>.tar.gz
```
Pushing a tag like `v1.3.0` runs `.github/workflows/build.yml`, which builds all platforms, runs `EchoCue --selftest` on each packaged app (UI, audio library, speech engine) and publishes a release.

It is a visible, normal window. Use it for practice and your own meetings, and follow the rules of any interview, exam or workplace that restricts AI assistance.

Independent project. Not affiliated with or endorsed by NVIDIA.

## GPU
Compute is Auto: an NVIDIA GPU is used for speech recognition when CUDA 12 and cuDNN 9 libraries are available (installed system-wide, or placed in a `cuda` folder next to the app or in the settings folder's `cuda` directory). Otherwise EchoCue runs on CPU and says why. Intel/AMD GPUs and Apple GPUs are not supported by the speech engine, so macOS always uses the CPU.
