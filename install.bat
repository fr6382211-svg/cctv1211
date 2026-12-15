@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Install CCTV Satpam
set "BASE=%~dp0"
if "%BASE:~-1%"=="\" set "BASE=%BASE:~0,-1%"
set "LOG=%BASE%\install_log.txt"
echo ==== Install CCTV Satpam (%date% %time%) ==== > "%LOG%"

echo.
echo ===================================================
echo   INSTALASI OTOMATIS CCTV SATPAM
echo   Tunggu sebentar, tidak perlu mengetik apa pun.
echo ===================================================
echo.

call :find_python
if defined PY_CMD goto :have_python

echo [1/5] Python 3.11-3.13 tidak ditemukan. Memasang Python 3.11 via winget...
where winget >nul 2>&1
if errorlevel 1 (
    echo [GAGAL] Python dan winget tidak tersedia. >> "%LOG%"
    echo [GAGAL] Python dan winget tidak ditemukan.
    echo Pasang Python 3.11 manual dari https://www.python.org/downloads/ ^(centang Add python.exe to PATH^).
    goto :fail
)
winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements --silent >> "%LOG%" 2>&1
call :find_python
if not defined PY_CMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [GAGAL] Python gagal dipasang otomatis. Cek install_log.txt.
    goto :fail
)

:have_python
echo [1/5] Menggunakan Python: !PY_CMD!
echo Python: !PY_CMD! >> "%LOG%"

call :check_ffmpeg
if defined HAS_FFMPEG goto :have_ffmpeg

echo [2/5] FFmpeg belum terpasang. Memasang FFmpeg...
where winget >nul 2>&1
if not errorlevel 1 (
    echo       - Mencoba lewat winget...
    winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements --silent >> "%LOG%" 2>&1
    call :check_ffmpeg
)
if defined HAS_FFMPEG goto :have_ffmpeg

echo       - Mengunduh FFmpeg langsung ^(tunggu sebentar^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $zip=Join-Path $env:TEMP 'ffmpeg_cctv.zip'; $ext=Join-Path $env:TEMP 'ffmpeg_cctv_ext'; $dst=Join-Path $env:BASE 'ffmpeg\bin'; Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile $zip -UseBasicParsing; if(Test-Path $ext){Remove-Item $ext -Recurse -Force}; Expand-Archive -Path $zip -DestinationPath $ext -Force; $exe=Get-ChildItem -Path $ext -Filter 'ffmpeg.exe' -Recurse | Select-Object -First 1; if(-not $exe){throw 'ffmpeg.exe tidak ditemukan dalam zip'}; New-Item -ItemType Directory -Path $dst -Force | Out-Null; Copy-Item $exe.FullName (Join-Path $dst 'ffmpeg.exe') -Force; Remove-Item $zip -Force -ErrorAction SilentlyContinue; Remove-Item $ext -Recurse -Force -ErrorAction SilentlyContinue" >> "%LOG%" 2>&1
call :check_ffmpeg
if defined HAS_FFMPEG goto :have_ffmpeg

echo [PERINGATAN] Unduhan FFmpeg utama gagal, akan dicoba cadangan lewat Python...
echo WARNING: Direct FFmpeg download failed >> "%LOG%"
goto :step_venv

:have_ffmpeg
echo [2/5] FFmpeg sudah tersedia.

:step_venv
if exist "venv\Scripts\python.exe" (
    echo [3/5] Virtual environment sudah ada.
    goto :step_pip
)
echo [3/5] Membuat virtual environment ^(venv^)...
!PY_CMD! -m venv venv >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [GAGAL] Tidak bisa membuat venv. Cek install_log.txt.
    goto :fail
)

:step_pip
set "VPY=%BASE%\venv\Scripts\python.exe"
echo [4/5] Memasang library AI dan dashboard ^(butuh internet, mohon tunggu^)...
"%VPY%" -m pip install --upgrade pip >> "%LOG%" 2>&1

"%VPY%" -c "import torch, torchvision" >nul 2>&1
if not errorlevel 1 goto :pip_reqs
echo       - Mengunduh PyTorch CPU...
"%VPY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [GAGAL] Gagal memasang PyTorch CPU. Cek koneksi internet dan install_log.txt.
    goto :fail
)

:pip_reqs
echo       - Mengunduh paket web, auth, dan AI lokal...
"%VPY%" -m pip install -r requirements.txt >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [GAGAL] Gagal memasang paket di requirements.txt. Cek install_log.txt.
    goto :fail
)
if exist "requirements-local.txt" (
    "%VPY%" -m pip install -r requirements-local.txt >> "%LOG%" 2>&1
    if errorlevel 1 (
        echo [GAGAL] Gagal memasang paket di requirements-local.txt. Cek install_log.txt.
        goto :fail
    )
)

call :check_ffmpeg
if defined HAS_FFMPEG goto :yolo_cache
echo       - Memasang cadangan FFmpeg ^(imageio-ffmpeg^)...
"%VPY%" -m pip install imageio-ffmpeg >> "%LOG%" 2>&1
"%VPY%" -c "import config; import shutil; assert shutil.which('ffmpeg')" >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [GAGAL] FFmpeg tetap tidak bisa dipasang otomatis. Cek koneksi internet dan install_log.txt.
    goto :fail
)

:yolo_cache
echo       - Menyiapkan model deteksi orang ^(yolov8n.pt^)...
"%VPY%" -c "from ultralytics import YOLO; YOLO('yolov8n.pt')" >> "%LOG%" 2>&1
if errorlevel 1 (
    echo [PERINGATAN] Model yolov8n.pt akan diunduh saat detektor mulai berjalan.
)

where cloudflared >nul 2>&1
if errorlevel 1 if not exist "%BASE%\cloudflared.exe" (
    echo       - Mengunduh jembatan Cloudflare Tunnel ^(cloudflared.exe^)...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile (Join-Path $env:BASE 'cloudflared.exe') -UseBasicParsing" >> "%LOG%" 2>&1
    if errorlevel 1 (
        echo [PERINGATAN] cloudflared.exe belum bisa diunduh otomatis. Tunnel Vercel bisa menyusul nanti.
    )
)

where go2rtc >nul 2>&1
if errorlevel 1 if not exist "%BASE%\go2rtc.exe" (
    echo       - Mengunduh mesin video WebRTC ^(go2rtc.exe^)...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $zip=Join-Path $env:TEMP 'go2rtc_cctv.zip'; $ext=Join-Path $env:TEMP 'go2rtc_cctv_ext'; Invoke-WebRequest -Uri 'https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_win64.zip' -OutFile $zip -UseBasicParsing; if(Test-Path $ext){Remove-Item $ext -Recurse -Force}; Expand-Archive -Path $zip -DestinationPath $ext -Force; $exe=Get-ChildItem -Path $ext -Filter 'go2rtc.exe' -Recurse | Select-Object -First 1; if(-not $exe){throw 'go2rtc.exe tidak ditemukan'}; Copy-Item $exe.FullName (Join-Path $env:BASE 'go2rtc.exe') -Force; Remove-Item $zip -Force -ErrorAction SilentlyContinue; Remove-Item $ext -Recurse -Force -ErrorAction SilentlyContinue" >> "%LOG%" 2>&1
    if errorlevel 1 (
        echo [PERINGATAN] go2rtc.exe belum bisa diunduh otomatis. Live video tetap berjalan via MJPEG/Snapshot.
    )
)

if not exist ".env" if exist ".env.example" (
    copy /Y ".env.example" ".env" >nul
)

set "SKIP_AUTOSTART=0"
if /I "%~1"=="--no-autostart" set "SKIP_AUTOSTART=1"
if /I "%~2"=="--no-autostart" set "SKIP_AUTOSTART=1"
if "!SKIP_AUTOSTART!"=="0" if exist "%BASE%\autostart.bat" (
    echo [5/6] Menyiapkan Auto-Start Windows agar CCTV menyala otomatis setelah restart...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\CCTV Satpam.lnk'); $s.TargetPath='%BASE%\run_all.bat'; $s.WorkingDirectory='%BASE%'; $s.WindowStyle=7; $s.Save()" >> "%LOG%" 2>&1
    if errorlevel 1 (
        echo       - Auto-Start shortcut dilewati ^(bisa dijalankan manual lewat autostart.bat^).
    ) else (
        echo       - Auto-Start Windows aktif di folder Startup.
    )
)

echo.
echo ===================================================
echo [6/6] INSTALASI CCTV SATPAM v7.0 SELESAI!
echo   - Python Venv : OK
echo   - FFmpeg      : OK
echo   - AI + YOLO   : OK
if exist "%BASE%\go2rtc.exe" (echo   - WebRTC      : go2rtc.exe OK) else (echo   - WebRTC      : cadangan MJPEG)
if exist "%BASE%\cloudflared.exe" (echo   - Tunnel      : cloudflared.exe OK) else (echo   - Tunnel      : belum terpasang)
echo   - Data Lama   : AMAN ^(tidak dihapus^)
echo ===================================================
if /I "%~1"=="--no-run" exit /b 0
echo       Menjalankan sistem CCTV dalam 3 detik...
echo       ^(Jika belum diisi, halaman setup akan terbuka di browser^)
timeout /t 3 /nobreak >nul
call "%BASE%\run_all.bat"
exit /b 0

:find_python
set "PY_CMD="
for %%V in (3.11 3.12 3.13) do (
    if not defined PY_CMD (
        py -%%V -c "import sys" >nul 2>&1
        if not errorlevel 1 set "PY_CMD=py -%%V"
    )
)
if defined PY_CMD exit /b 0
for %%P in (
    "%LocalAppData%\Programs\Python\Python311\python.exe"
    "%LocalAppData%\Programs\Python\Python312\python.exe"
    "%LocalAppData%\Programs\Python\Python313\python.exe"
    "C:\Program Files\Python311\python.exe"
    "C:\Program Files\Python312\python.exe"
    "C:\Program Files\Python313\python.exe"
) do (
    if not defined PY_CMD if exist %%P set "PY_CMD=%%P"
)
if defined PY_CMD exit /b 0
python -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"
exit /b 0

:check_ffmpeg
set "HAS_FFMPEG="
where ffmpeg >nul 2>&1
if not errorlevel 1 (
    set "HAS_FFMPEG=1"
    exit /b 0
)
for %%F in (
    "%BASE%\ffmpeg\bin\ffmpeg.exe"
    "%BASE%\ffmpeg\ffmpeg.exe"
    "C:\ffmpeg\bin\ffmpeg.exe"
    "C:\Program Files\ffmpeg\bin\ffmpeg.exe"
    "%ProgramData%\chocolatey\bin\ffmpeg.exe"
    "%UserProfile%\scoop\shims\ffmpeg.exe"
    "%LocalAppData%\Microsoft\WinGet\Links\ffmpeg.exe"
) do (
    if not defined HAS_FFMPEG if exist %%F set "HAS_FFMPEG=1"
)
if defined HAS_FFMPEG exit /b 0
for /d %%D in ("%LocalAppData%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do (
    for /f "delims=" %%F in ('dir /s /b "%%D\ffmpeg.exe" 2^>nul') do set "HAS_FFMPEG=1"
)
exit /b 0

:fail
echo.
echo Lihat detail error di: %LOG%
cmd /k echo Tutup jendela ini dengan tombol X setelah membaca pesan error.
exit /b 1
