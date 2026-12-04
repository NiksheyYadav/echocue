# EchoCue

Hears them. Writes your answer. A small always-on-top overlay for Windows 10/11 that listens to the other person through your speakers (WASAPI loopback), transcribes locally with faster-whisper, and streams an answer from an NVIDIA NIM model.

**Download:** see the [latest release](../../releases/latest) or the project site.

## Run from source
```powershell
pip install -r requirements.txt
python main.py
```
Paste your own NVIDIA API key in the app (Setup button shows how to get one at https://build.nvidia.com/settings/api-keys), or copy `.env.example` to `.env`.

## Build the Windows app
```powershell
.\build.ps1
```

It is a visible, normal window. Use it for practice and your own meetings, and follow the rules of any interview, exam or workplace that restricts AI assistance.

Independent project. Not affiliated with or endorsed by NVIDIA.

## GPU
Compute is Auto: an NVIDIA GPU is used for speech recognition when CUDA 12 and cuDNN 9 libraries are available (installed system-wide, or DLLs placed in a `cuda` folder next to `EchoCue.exe` or in `%APPDATA%\EchoCue\cuda`). Otherwise EchoCue runs on CPU and says why. Intel/AMD GPUs are not supported by the speech engine.
