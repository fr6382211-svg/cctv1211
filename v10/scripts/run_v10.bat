@echo off
cd /d "%~dp0\..\.."
title CCTV Satpam v10
if not exist "venv\Scripts\python.exe" (
    echo [PERINGATAN] venv belum ada. Jalankan install.bat terlebih dahulu.
    timeout /t 8 /nobreak >nul
    exit /b 1
)
"venv\Scripts\python.exe" -m v10.backend.main
