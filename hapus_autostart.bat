@echo off
title Hapus Auto-Start CCTV Satpam
set "LNK=%AppData%\Microsoft\Windows\Start Menu\Programs\Startup\CCTV_Satpam.lnk"
if exist "%LNK%" (
    del /F /Q "%LNK%"
    echo Auto-start CCTV Satpam sudah dihapus.
) else (
    echo Auto-start memang tidak aktif.
)
timeout /t 5 /nobreak >nul
