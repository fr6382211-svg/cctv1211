@echo off
chcp 65001 >nul
title Pasang CCTV Satpam
cd /d "%~dp0"
echo.
echo   Memasang CCTV Satpam. Tidak ada yang perlu diketik.
echo   Kalau muncul jendela izin Windows, klik Ya.
echo.
if not exist "venv\Scripts\python.exe" (
    call install.bat --no-run --no-autostart
    if errorlevel 1 exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "v10\satpam\windows\pasang.ps1"
