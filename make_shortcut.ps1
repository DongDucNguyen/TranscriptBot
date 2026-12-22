# Tạo shortcut "TranscriptBot" (double-click để mở giao diện) trong thư mục dự án và trên Desktop.
# Dùng pythonw.exe của .venv (đã được Windows tin cậy) nên chạy được cả khi Smart App Control đang bật.
# Chạy:  powershell -ExecutionPolicy Bypass -File make_shortcut.ps1
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "Chưa có .venv. Cài trước: python -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements.txt" }

$shell = New-Object -ComObject WScript.Shell
$targets = @((Join-Path $root "TranscriptBot.lnk"), (Join-Path ([Environment]::GetFolderPath("Desktop")) "TranscriptBot.lnk"))
foreach ($path in $targets) {
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $pythonw
    $lnk.Arguments = "`"$(Join-Path $root 'launcher.py')`""
    $lnk.WorkingDirectory = $root
    $lnk.Description = "YouTube Transcript Bot"
    $lnk.IconLocation = "$pythonw,0"
    $lnk.Save()
    Write-Host "Created: $path"
}
