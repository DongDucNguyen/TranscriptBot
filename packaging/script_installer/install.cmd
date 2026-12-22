@echo off
rem Bo cai TranscriptBot cho Windows (khong can quyen admin, chay duoc khi bat Smart App Control).
rem Dung Python chinh thuc (da ky so) + thu vien tu PyPI, khong tao file .exe chua ky.
rem Bien moi truong cho kiem thu: TB_INSTALL_DIR, TB_NO_SHORTCUTS=1, TB_WHISPER=0/1
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title TranscriptBot - Cai dat

set "SRC=%~dp0"
set "DEST=%LOCALAPPDATA%\TranscriptBot"
if defined TB_INSTALL_DIR set "DEST=%TB_INSTALL_DIR%"
set "VENV=%DEST%\venv"
set "APPDIR=%DEST%\app"

echo ============================================
echo   Cài đặt TranscriptBot
echo   Thư mục cài: %DEST%
echo   Kết quả lưu ở: Documents\TranscriptBot
echo ============================================
echo.

rem ---------------------------------------------------------------- Python
call :find_python
if not defined PY (
    echo Chưa có Python 3.10+ ^(kèm tkinter^). Đang cài Python 3.12 bằng winget...
    where winget >nul 2>&1 && (
        winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    )
    call :find_python
)
if not defined PY (
    echo.
    echo [LỖI] Không tìm thấy Python 3.10 trở lên.
    echo Hãy cài Python từ https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^)
    echo rồi chạy lại install.cmd.
    goto :fail
)
echo Dùng Python: !PY!
echo.

rem ------------------------------------------------------------ Copy app
echo [1/4] Sao chép ứng dụng...
if exist "%APPDIR%" rmdir /s /q "%APPDIR%"
robocopy "%SRC%app" "%APPDIR%" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 ( echo [LỖI] Sao chép thất bại. & goto :fail )
echo installed>"%APPDIR%\installed.txt"
copy /y "%SRC%uninstall.cmd" "%DEST%\uninstall.cmd" >nul

rem ------------------------------------------------------- Virtualenv/pip
echo [2/4] Tạo môi trường Python...
if not exist "%VENV%\Scripts\python.exe" (
    !PY! -m venv "%VENV%" || ( echo [LỖI] Không tạo được venv. & goto :fail )
)
echo [3/4] Cài thư viện ^(cần Internet, có thể mất vài phút^)...
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%APPDIR%\requirements.txt" || ( echo [LỖI] Cài thư viện thất bại. & goto :fail )

set "WANT_WHISPER=%TB_WHISPER%"
if not defined WANT_WHISPER (
    echo.
    echo Cài thêm Speech-to-Text ^(Whisper^) cho video không có phụ đề? Tải thêm khoảng 300 MB.
    choice /C YN /N /M "Cài Whisper? [Y/N]: "
    if errorlevel 2 ( set "WANT_WHISPER=0" ) else ( set "WANT_WHISPER=1" )
)
if "%WANT_WHISPER%"=="1" (
    "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%APPDIR%\requirements-optional.txt" || echo [CẢNH BÁO] Không cài được Whisper - các chức năng khác vẫn dùng bình thường.
)
"%VENV%\Scripts\python.exe" -m compileall -q "%APPDIR%" >nul 2>&1

rem ------------------------------------------------------------ Shortcuts
echo [4/4] Tạo shortcut...
if "%TB_NO_SHORTCUTS%"=="1" goto :done
set "PSCMD=$s=New-Object -ComObject WScript.Shell;"
set "PSCMD=!PSCMD! foreach($p in @([Environment]::GetFolderPath('Programs')+'\TranscriptBot.lnk',[Environment]::GetFolderPath('Desktop')+'\TranscriptBot.lnk')){"
set "PSCMD=!PSCMD! $l=$s.CreateShortcut($p); $l.TargetPath='%VENV%\Scripts\pythonw.exe'; $l.Arguments='\"%APPDIR%\launcher.py\"';"
set "PSCMD=!PSCMD! $l.WorkingDirectory='%APPDIR%'; $l.IconLocation='%APPDIR%\packaging\icon.ico,0'; $l.Description='YouTube Transcript Bot'; $l.Save()}"
powershell -NoProfile -ExecutionPolicy Bypass -Command "!PSCMD!" || echo [CẢNH BÁO] Không tạo được shortcut. Mở bằng: "%VENV%\Scripts\pythonw.exe" "%APPDIR%\launcher.py"

set "UKEY=HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\TranscriptBot"
set "VER=unknown"
if exist "%SRC%version.txt" set /p VER=<"%SRC%version.txt"
reg add "%UKEY%" /f /v DisplayName /d "TranscriptBot" >nul
reg add "%UKEY%" /f /v DisplayVersion /d "!VER!" >nul
reg add "%UKEY%" /f /v Publisher /d "TranscriptBot" >nul
reg add "%UKEY%" /f /v DisplayIcon /d "%APPDIR%\packaging\icon.ico" >nul
reg add "%UKEY%" /f /v InstallLocation /d "%DEST%" >nul
reg add "%UKEY%" /f /v UninstallString /d "\"%DEST%\uninstall.cmd\"" >nul
reg add "%UKEY%" /f /v NoModify /t REG_DWORD /d 1 >nul
reg add "%UKEY%" /f /v NoRepair /t REG_DWORD /d 1 >nul

:done
echo.
echo ============================================
echo   Cài đặt xong. Mở "TranscriptBot" từ Start Menu hoặc Desktop.
echo   Gỡ cài đặt: Settings ^> Apps, hoặc chạy %DEST%\uninstall.cmd
echo ============================================
if not "%TB_NO_SHORTCUTS%"=="1" start "" "%VENV%\Scripts\pythonw.exe" "%APPDIR%\launcher.py"
if not defined TB_INSTALL_DIR pause
exit /b 0

:fail
echo.
echo Cài đặt chưa hoàn tất.
if not defined TB_INSTALL_DIR pause
exit /b 1

rem Tìm Python >= 3.10 có tkinter; đặt biến PY
:find_python
set "PY="
set "CHECK=import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
for %%C in ("py -3.13" "py -3.12" "py -3.11" "py -3.10" "py -3" "python") do (
    if not defined PY (
        %%~C -c "%CHECK%" >nul 2>&1 && set "PY=%%~C"
    )
)
rem Python vừa cài bằng winget chưa có trong PATH của cửa sổ này -> thử đường dẫn trực tiếp
for %%P in ("%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%LOCALAPPDATA%\Programs\Python\Python311\python.exe") do (
    if not defined PY if exist "%%~P" (
        "%%~P" -c "%CHECK%" >nul 2>&1 && set PY="%%~P"
    )
)
exit /b 0
