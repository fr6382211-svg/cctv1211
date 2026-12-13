@echo off
title Aplikasi Desktop CCTV Satpam
set "APP_URL=https://cctv1211.vercel.app"

for %%P in (
  "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
  "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
  "%ProgramFiles%\Google\Chrome\Application\chrome.exe"
  "%LocalAppData%\Google\Chrome\Application\chrome.exe"
) do (
  if exist "%%~P" (
    start "" "%%~P" --app=%APP_URL%
    exit /b 0
  )
)

start "" "%APP_URL%"
