@echo off
setlocal EnableDelayedExpansion
title UPDATE OTOMATIS KE CCTV SATPAM v12 (TANPA GIT & TANPA KEYBOARD)

echo ==============================================================
echo   UPDATE OTOMATIS KE CCTV SATPAM v12 (TANPA GIT, CUKUP KLIK!)
echo   Tidak perlu mengetik apa pun. Tunggu sampai selesai...
echo ==============================================================
echo.

rem 1. Cari folder proyek CCTV Satpam secara otomatis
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
    for /f "delims=" %%F in ('where /r "%USERPROFILE%" run_all.bat 2^>nul') do (
        if not defined PROJ set "PROJ=%%~dpF"
    )
)
if not defined PROJ (
    echo [GAGAL] Folder proyek CCTV ^(run_all.bat^) tidak ditemukan.
    timeout /t 12 /nobreak >nul
    exit /b 1
)
if "%PROJ:~-1%"=="\" set "PROJ=%PROJ:~0,-1%"
echo [1/4] Folder CCTV ditemukan: "%PROJ%"
cd /d "%PROJ%"

echo [2/4] Mengunduh kode terbaru CCTV Satpam v10 dari GitHub ^(tanpa git^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; " ^
  "$zip=Join-Path $env:TEMP 'cctv_v10_repo.zip'; $ext=Join-Path $env:TEMP 'cctv_v10_repo_ext'; " ^
  "Invoke-WebRequest -Uri 'https://github.com/fr6382211-svg/cctv1211/archive/refs/heads/v10.zip' -OutFile $zip -UseBasicParsing; " ^
  "if(Test-Path $ext){Remove-Item $ext -Recurse -Force}; Expand-Archive -Path $zip -DestinationPath $ext -Force; " ^
  "$src=Get-ChildItem -Path $ext -Directory | Select-Object -First 1; " ^
  "$v10src=Join-Path $src.FullName 'v10'; if(-not (Test-Path $v10src)){throw 'Folder v10 tidak ditemukan di ZIP'}; " ^
  "$v10dst=Join-Path '%PROJ%' 'v10'; if(-not (Test-Path $v10dst)){New-Item -ItemType Directory -Path $v10dst -Force | Out-Null}; " ^
  "Copy-Item -Path (Join-Path $v10src '*') -Destination $v10dst -Recurse -Force; " ^
  "$nested=Join-Path $v10dst 'v10'; if(Test-Path $nested){Remove-Item $nested -Recurse -Force -ErrorAction SilentlyContinue}; " ^
  "Get-ChildItem -Path (Join-Path $v10dst 'backend') -Directory -Recurse -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue; " ^
  "Remove-Item $zip -Force -ErrorAction SilentlyContinue; Remove-Item $ext -Recurse -Force -ErrorAction SilentlyContinue; " ^
  "Write-Host '      Kode v10 berhasil diperbarui! (.env, data, dan venv aman)'"
if errorlevel 1 (
    echo [GAGAL] Unduhan v10 dari GitHub gagal. Cek koneksi internet laptop lama.
    timeout /t 12 /nobreak >nul
    exit /b 1
)

echo [3/4] Memperbarui Auto-Start Windows ke v10...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\CCTV Satpam.lnk'); $s.TargetPath='%PROJ%\v10\scripts\run_v10.bat'; $s.WorkingDirectory='%PROJ%'; $s.WindowStyle=7; $s.Save()" >nul 2>&1

echo [4/4] Menjalankan perpindahan aman ke v10 ^(auto-rollback 2 menit^)...
call "%PROJ%\v10\scripts\switch_to_v10.bat"
exit /b %errorlevel%
