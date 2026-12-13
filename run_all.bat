@echo off
rem Jalankan seluruh sistem CCTV (Windows)
cd /d "%~dp0"
title CCTV Satpam
if not exist "venv\Scripts\python.exe" (
    echo Belum terpasang. Menjalankan install.bat otomatis...
    call "%~dp0install.bat" --no-run
    if errorlevel 1 exit /b %errorlevel%
)
"venv\Scripts\python.exe" main.py
if errorlevel 1 (
    echo.
    echo [PERINGATAN] Sistem CCTV berhenti dengan error.
    cmd /k echo Tutup jendela ini dengan tombol X setelah membaca pesan di atas.
)
