@echo off
rem Dipanggil oleh UPDATE_KE_V10_KLIK_GANDA.bat sesudah kode terbaru diunduh. Tidak ada yang perlu diketik.
cd /d "%~dp0\..\.."
title CCTV Satpam - memasang versi terbaru
if not exist "venv\Scripts\python.exe" (
    echo [BATAL] Python untuk CCTV belum terpasang di folder ini. Sistem yang sekarang tidak disentuh.
    timeout /t 15 /nobreak >nul
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\satpam\windows\perbarui.ps1" "%cd%"
set "HASIL=%errorlevel%"
timeout /t 15 /nobreak >nul
exit /b %HASIL%
