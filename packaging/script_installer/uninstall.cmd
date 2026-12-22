@echo off
rem Go cai TranscriptBot. KHONG xoa Documents\TranscriptBot (transcript va cache cua ban).
setlocal EnableExtensions
chcp 65001 >nul
set "DEST=%~dp0"
set "DEST=%DEST:~0,-1%"

echo Gỡ cài đặt TranscriptBot khỏi: %DEST%
echo (Transcript trong Documents\TranscriptBot được giữ lại.)
if not defined TB_INSTALL_DIR (
    choice /C YN /N /M "Tiếp tục? [Y/N]: "
    if errorlevel 2 exit /b 1
)

taskkill /f /fi "WINDOWTITLE eq YouTube Transcript Bot*" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach($p in @([Environment]::GetFolderPath('Programs')+'\TranscriptBot.lnk',[Environment]::GetFolderPath('Desktop')+'\TranscriptBot.lnk')){ if(Test-Path $p){ Remove-Item -LiteralPath $p -Force } }" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TranscriptBot" /f >nul 2>&1

echo Đã gỡ cài đặt TranscriptBot.
cd /d "%TEMP%"
rem Xóa luôn thư mục chứa file này (mẹo "(goto)" để cmd không báo lỗi khi file tự xóa)
(goto) 2>nul & rmdir /s /q "%DEST%"
