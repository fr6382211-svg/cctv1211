@echo off
setlocal
cd /d "%~dp0"
title Pasang Auto-Start CCTV Satpam
set "BASE=%~dp0"
if "%BASE:~-1%"=="\" set "BASE=%BASE:~0,-1%"
set "LNK=%AppData%\Microsoft\Windows\Start Menu\Programs\Startup\CCTV_Satpam.lnk"

echo Memasang shortcut auto-start saat Windows menyala...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $s.TargetPath=Join-Path $env:BASE 'run_all.bat'; $s.WorkingDirectory=$env:BASE; $s.WindowStyle=7; $s.Save()"
if errorlevel 1 (
    echo [GAGAL] Tidak bisa membuat shortcut Startup.
    cmd /k echo Tutup jendela ini dengan tombol X.
    exit /b 1
)

echo Mengatur agar laptop tidak tidur ^(Sleep^) saat dicolok listrik...
powercfg /change standby-timeout-ac 0 >nul 2>&1
powercfg /change hibernate-timeout-ac 0 >nul 2>&1
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0 >nul 2>&1
powercfg /setactive SCHEME_CURRENT >nul 2>&1

echo.
echo SELESAI!
echo - CCTV Satpam akan menyala otomatis setiap laptop dinyalakan.
echo - Untuk mematikan auto-start nanti, klik dua kali hapus_autostart.bat.
echo.
timeout /t 8 /nobreak >nul
