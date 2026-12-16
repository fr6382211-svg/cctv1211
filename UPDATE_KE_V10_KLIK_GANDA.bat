@echo off
setlocal EnableDelayedExpansion
title UPDATE OTOMATIS KE CCTV SATPAM v10 (TANPA KEYBOARD)

echo ==============================================================
echo   UPDATE OTOMATIS KE CCTV SATPAM v10 (CUKUP KLIK GANDA!)
echo   Tidak perlu mengetik apa pun. Tunggu sampai selesai...
echo ==============================================================
echo.

rem Cari folder proyek CCTV Satpam secara otomatis
set "PROJ="
for %%D in (
    "%~dp0"
    "%USERPROFILE%\Documents\cctvv"
    "%USERPROFILE%\Desktop\cctvv"
    "C:\cctvv"
    "D:\cctvv"
) do (
    if not defined PROJ if exist "%%~D\run_all.bat" set "PROJ=%%~D"
)

if not defined PROJ (
    echo [INFO] Mencari folder cctvv di profil Windows...
    for /f "delims=" %%F in ('where /r "%USERPROFILE%" run_all.bat 2^>nul') do (
        if not defined PROJ set "PROJ=%%~dpF"
    )
)

if not defined PROJ (
    echo [GAGAL] Folder proyek CCTV ^(run_all.bat^) tidak ditemukan otomatis.
    echo Pindahkan file ini ke dalam folder cctvv lalu klik ganda lagi.
    timeout /t 12 /nobreak >nul
    exit /b 1
)

if "%PROJ:~-1%"=="\" set "PROJ=%PROJ:~0,-1%"
echo [1/4] Folder CCTV ditemukan: "%PROJ%"
cd /d "%PROJ%"

echo [2/4] Mengambil kode terbaru CCTV Satpam v10 dari GitHub...
git fetch origin
git checkout v10
if errorlevel 1 git checkout -b v10 origin/v10
git pull origin v10

echo [3/4] Memperbarui Auto-Start Windows ke v10...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\CCTV Satpam.lnk'); $s.TargetPath='%PROJ%\v10\scripts\run_v10.bat'; $s.WorkingDirectory='%PROJ%'; $s.WindowStyle=7; $s.Save()" >nul 2>&1

echo [4/4] Menjalankan perpindahan aman ke v10 ^(auto-rollback 2 menit^)...
call "%PROJ%\v10\scripts\switch_to_v10.bat"
exit /b %errorlevel%
