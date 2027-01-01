@echo off
rem Membuka layar CCTV. Bila server belum menyala, sekalian dinyalakan.
cd /d "%~dp0..\..\.."
start "CCTV Satpam" /min "venv\Scripts\python.exe" -m v10.backend.main
