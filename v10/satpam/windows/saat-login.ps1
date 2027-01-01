# Dijalankan server sendiri, tanpa izin administrator: CCTV menyala saat login dan laptop tidak tidur.
param([Parameter(Mandatory = $true)][string]$Root)
$ErrorActionPreference = 'Stop'
$run = Join-Path $Root 'v10\scripts\run_v10.bat'
if (-not (Test-Path $run)) { throw "Tidak ada: $run" }
$dir = [Environment]::GetFolderPath('Startup')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $dir 'CCTV Satpam.lnk'))
$s.TargetPath = $run
$s.WorkingDirectory = $Root
$s.WindowStyle = 7
$s.Save()
# Pintasan dari autostart.bat menjalankan sistem yang jauh lebih lama dan berebut port dengan yang sekarang.
$old = Join-Path $dir 'CCTV_Satpam.lnk'
if (Test-Path $old) { Remove-Item $old -Force }
$ErrorActionPreference = 'Continue'
powercfg /change standby-timeout-ac 0 2>$null | Out-Null
powercfg /change hibernate-timeout-ac 0 2>$null | Out-Null
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0 2>$null | Out-Null
powercfg /setactive SCHEME_CURRENT 2>$null | Out-Null
exit 0
