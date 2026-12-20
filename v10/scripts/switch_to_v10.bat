@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0\..\.."
title Pindah Aman ke CCTV Satpam v10 (Auto-Rollback 2 Menit)

echo ============================================================
echo   PINDAH AMAN KE CCTV SATPAM v10 (Target Jeda ^< 30 Detik)
echo   Data lama, .env, dan akun TIDAK dihapus.
echo   Jika v10 gagal dalam 2 menit, sistem lama otomatis nyala!
echo ============================================================

if not exist "venv\Scripts\python.exe" (
    echo [BATAL] venv\Scripts\python.exe tidak ditemukan. Sistem lama tidak disentuh.
    timeout /t 8 /nobreak >nul
    exit /b 1
)

if not exist "go2rtc.exe" (
    echo [INFO] Mengunduh go2rtc.exe terlebih dahulu sebelum memutus sistem lama...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { $zip=Join-Path $env:TEMP 'go2rtc_v10.zip'; $ext=Join-Path $env:TEMP 'go2rtc_v10_ext'; Invoke-WebRequest -Uri 'https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_win64.zip' -OutFile $zip -UseBasicParsing; if(Test-Path $ext){Remove-Item $ext -Recurse -Force}; Expand-Archive -Path $zip -DestinationPath $ext -Force; $exe=Get-ChildItem -Path $ext -Filter '*.exe' -Recurse | Select-Object -First 1; if($exe){ Copy-Item $exe.FullName 'go2rtc.exe' -Force; Write-Host '      go2rtc.exe OK!' } } catch { Write-Host '[PERINGATAN] go2rtc.exe gagal diunduh, v10 tetap berjalan pakai RTSP langsung.' }"
)

echo [1/3] Menghentikan proses sistem lama secara bersih...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'main\.py|detector\.py|recorder\.py|server\.py|v10\.backend|go2rtc|cloudflared' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 2 /nobreak >nul

echo [1b] Membuka port Firewall LAN (8000 API & 8555 WebRTC)...
netsh advfirewall firewall show rule name="CCTV Satpam API" >nul 2>&1 || netsh advfirewall firewall add rule name="CCTV Satpam API" dir=in action=allow protocol=TCP localport=8000 >nul 2>&1
netsh advfirewall firewall show rule name="CCTV Satpam WebRTC TCP" >nul 2>&1 || netsh advfirewall firewall add rule name="CCTV Satpam WebRTC TCP" dir=in action=allow protocol=TCP localport=8555 >nul 2>&1
netsh advfirewall firewall show rule name="CCTV Satpam WebRTC UDP" >nul 2>&1 || netsh advfirewall firewall add rule name="CCTV Satpam WebRTC UDP" dir=in action=allow protocol=UDP localport=8555 >nul 2>&1

echo [1c] Memeriksa library EZVIZ Cloud (pyezvizapi)...
"venv\Scripts\python.exe" -c "import pyezvizapi" >nul 2>&1 || (
    echo       Memasang pyezvizapi otomatis untuk kontrol lampu/sirine EZVIZ Cloud...
    "venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check pyezvizapi >nul 2>&1
)

echo [2/3] Menyalakan CCTV Satpam v12 (go2rtc 1-koneksi + API + Svelte 5)...
start "CCTV Satpam v10" /min cmd /c "%~dp0run_v10.bat"

echo [3/3] Memverifikasi kesehatan v12 (batas tunggu 120 detik)...
set "OK=0"
for /L %%I in (1,1,40) do (
    timeout /t 3 /nobreak >nul
    powershell -NoProfile -Command "try { $r=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/app-version' -TimeoutSec 2; $v=0.0; if([double]::TryParse([string]$r.version,[ref]$v) -and $v -ge 10.0){ exit 0 } else { exit 1 } } catch { exit 1 }"
    if not errorlevel 1 (
        set "OK=1"
        goto :done_check
    )
    echo       Menunggu v12 siap... ^(%%I/40^)
)

:done_check
if "!OK!"=="1" (
    echo.
    echo [SUKSES] CCTV Satpam v10 AKTIF dan sehat di http://127.0.0.1:8000 !
    timeout /t 6 /nobreak >nul
    exit /b 0
)

echo.
echo [ROLLBACK] v10 gagal merespons dalam 2 menit! Menyalakan kembali sistem lama...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'v10\.backend|go2rtc' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
start "CCTV Satpam (Rollback)" "%cd%\run_all.bat"
echo Sistem lama sudah dinyalakan kembali.
timeout /t 8 /nobreak >nul
exit /b 1
