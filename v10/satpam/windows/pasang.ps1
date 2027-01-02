# Mengatur laptop agar CCTV menyala sendiri tanpa keyboard dan tanpa login Windows.
# Dibuka lewat tombol di layar laptop atau PASANG_CCTV.bat. Aman dijalankan berulang kali.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
if ($PSScriptRoot -match '\\releases\\[0-9a-f]{16,64}\\') { $root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..\..\..\..')).Path }

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  # Pemilik laptop dicatat dulu, karena jendela administrator bisa memakai akun lain.
  $who = [Security.Principal.WindowsIdentity]::GetCurrent().Name
  Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" `"$who`""
  exit
}
$user = if ($args.Count -gt 0) { $args[0] } else { [Security.Principal.WindowsIdentity]::GetCurrent().Name }

Add-Type -AssemblyName System.Windows.Forms
$quiet = $args.Count -gt 1 -and $args[1] -eq 'diam'
function Show-Info($text, $icon) { if ($quiet) { return }; [void][Windows.Forms.MessageBox]::Show($text, 'CCTV Satpam', 'OK', $icon) }

try {
  $py = Join-Path $root 'venv\Scripts\python.exe'
  if (-not (Test-Path $py)) { throw "Python untuk CCTV belum terpasang. Klik dua kali PASANG_CCTV.bat dulu." }

  # 1. Menyala bersama laptop, sebelum login. S4U: tidak perlu menyimpan password Windows.
  $action = New-ScheduledTaskAction -Execute $py -Argument '-m v10.backend.main' -WorkingDirectory $root
  $boot = New-ScheduledTaskTrigger -AtStartup
  $boot.Delay = 'PT20S'
  # Jaring pengaman: dicek tiap 5 menit. Bila sudah menyala, pemeriksaan ini tidak melakukan apa pun.
  $again = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
  $who = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
  $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
  Register-ScheduledTask -TaskName 'CCTV Satpam' -Action $action -Trigger $boot, $again -Principal $who -Settings $set -Force | Out-Null

  # 2. Pintasan saat login hanya membuka layar CCTV, karena servernya sudah menyala.
  foreach ($old in 'CCTV Satpam.lnk', 'CCTV_Satpam.lnk') {
    $p = Join-Path ([Environment]::GetFolderPath('Startup')) $old
    if (Test-Path $p) { Remove-Item $p -Force }
  }
  $shell = New-Object -ComObject WScript.Shell
  foreach ($dir in [Environment]::GetFolderPath('CommonStartup'), [Environment]::GetFolderPath('CommonDesktopDirectory')) {
    $s = $shell.CreateShortcut((Join-Path $dir 'Layar CCTV.lnk'))
    $s.TargetPath = Join-Path $root 'v10\satpam\windows\layar.cmd'
    $s.WindowStyle = 7
    $s.Save()
  }

  # 3. Laptop tidak tidur, dan tetap bekerja saat layarnya ditutup.
  powercfg /change standby-timeout-ac 0 | Out-Null
  powercfg /change hibernate-timeout-ac 0 | Out-Null
  powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0 | Out-Null
  powercfg /setactive SCHEME_CURRENT | Out-Null

  # 4. HP di Wi-Fi rumah boleh membuka aplikasi dan siaran langsung.
  $port = 8000
  $cfgFile = Join-Path $root 'data\satpam\config.json'
  if (Test-Path $cfgFile) { $v = (Get-Content $cfgFile -Raw | ConvertFrom-Json).web_port; if ($v) { $port = $v } }
  Get-NetFirewallRule -DisplayName 'CCTV Satpam*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  New-NetFirewallRule -DisplayName 'CCTV Satpam' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port, 8555 -RemoteAddress LocalSubnet | Out-Null
  New-NetFirewallRule -DisplayName 'CCTV Satpam UDP' -Direction Inbound -Action Allow -Protocol UDP -LocalPort 8555 -RemoteAddress LocalSubnet | Out-Null

  # 5. Ganti server yang sedang berjalan dengan yang dijalankan Windows.
  Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'v10\.(backend|satpam|pusat)' -and $_.ProcessId -ne $PID } | ForEach-Object { & taskkill /F /T /PID $_.ProcessId 2>&1 | Out-Null }
  Start-Sleep -Seconds 3
  Start-ScheduledTask -TaskName 'CCTV Satpam'
  $ok = $false
  for ($i = 0; $i -lt 60 -and -not $ok; $i++) {
    Start-Sleep -Seconds 3
    try { $ok = (Invoke-RestMethod "http://127.0.0.1:$($port + 10)/healthz" -TimeoutSec 3).ok } catch { }
  }
  if (-not $ok) { throw 'Server belum menjawab setelah 3 menit.' }
  $mark = Join-Path $root 'data\satpam\autostart.ok'
  Set-Content -Path $mark -Value (Get-Date -Format s)
  if (-not $quiet) { Start-Process "http://127.0.0.1:$($port + 10)/" }
  Show-Info "Selesai. CCTV sekarang menyala sendiri setiap laptop hidup, tanpa perlu login." 'Information'
} catch {
  # Jangan pernah meninggalkan CCTV dalam keadaan mati.
  $msg = $_.Exception.Message
  try { Start-Process (Join-Path $root 'v10\scripts\run_v10.bat') -WorkingDirectory $root -WindowStyle Minimized } catch { }
  Show-Info "Belum berhasil: $msg`n`nCCTV dijalankan dengan cara lama." 'Warning'
  exit 1
}
