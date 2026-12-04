# Builds the Windows app into dist\EchoCue\ (onedir) and zips it to dist\EchoCue-Windows.zip
# Usage:  .\build.ps1            (windowed release)
#         .\build.ps1 -Console   (console build for debugging)
param([switch]$Console, [string]$Python = "python")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$mode = if ($Console) { "--console" } else { "--noconsole" }
& $Python -m PyInstaller --noconfirm --clean --name EchoCue $mode `
  --icon assets/icon.ico --add-data "assets;assets" `
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime `
  --collect-all av --collect-all pyaudiowpatch `
  --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 `
  --exclude-module gradio --exclude-module matplotlib --exclude-module tkinter `
  echocue.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

if (-not $Console) {
  Copy-Item .env.example dist\EchoCue\.env.example -Force
  $zip = "dist\EchoCue-Windows.zip"
  if (Test-Path $zip) { Remove-Item $zip }
  Compress-Archive -Path dist\EchoCue -DestinationPath $zip
  "{0}  ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)
}

