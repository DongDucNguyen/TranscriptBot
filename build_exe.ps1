# Đóng gói TranscriptBot.exe bản PORTABLE (1 file, có giao diện) bằng PyInstaller.
# Bộ cài đặt cho máy khác: xem packaging/build.py.
# Chạy:  powershell -ExecutionPolicy Bypass -File build_exe.ps1
# Kết quả: dist\TranscriptBot.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    python -m venv .venv
}
& $py -m pip install -q -U pip
& $py -m pip install -q -r requirements.txt -r requirements-optional.txt pyinstaller

& $py -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name TranscriptBot `
    --collect-submodules uvicorn `
    --collect-submodules extractors `
    --collect-submodules services `
    --collect-data faster_whisper `
    --collect-binaries ctranslate2 `
    --hidden-import webvtt `
    --exclude-module pytest `
    --exclude-module matplotlib `
    launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
# Bản portable: có portable.txt cạnh exe thì kết quả lưu ngay cạnh exe (không vào Documents)
Set-Content -Path "dist\portable.txt" -Value "portable" -Encoding ascii

Write-Host ""
Write-Host "Done: $PSScriptRoot\dist\TranscriptBot.exe" -ForegroundColor Green
