# Mengganti server yang sedang berjalan dengan kode yang baru diunduh. Data, .env, dan venv tidak disentuh.
param([Parameter(Mandatory = $true)][string]$Root)
$ErrorActionPreference = 'Continue'
$py = Join-Path $Root 'venv\Scripts\python.exe'

function Get-Cctv {
  Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and $_.Name -match '^(python|pythonw|go2rtc|cloudflared|ffmpeg)' -and
    $_.CommandLine -match 'v10\.(backend|satpam|pusat)|go2rtc|cloudflared|:28554/|:8554/|(^|[\s"\\])(main|detector|recorder|server)\.py'
  }
}

Write-Host '[1/3] Menghentikan server yang sedang berjalan...'
# Dua putaran: pengawas bisa sempat menyalakan anaknya lagi di antara pemeriksaan.
foreach ($n in 1, 2) {
  Get-Cctv | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 2
}

Set-Location $Root
& $py -m v10.satpam.updater --bawaan
foreach ($r in @(@('CCTV Satpam API', 'TCP', '8000'), @('CCTV Satpam WebRTC TCP', 'TCP', '8555'), @('CCTV Satpam WebRTC UDP', 'UDP', '8555'))) {
  netsh advfirewall firewall show rule "name=$($r[0])" 2>&1 | Out-Null
  if ($LASTEXITCODE -ne 0) { netsh advfirewall firewall add rule "name=$($r[0])" dir=in action=allow "protocol=$($r[1])" "localport=$($r[2])" 2>&1 | Out-Null }
}

Write-Host '[2/3] Menyalakan versi terbaru...'
$run = Join-Path $Root 'v10\scripts\run_v10.bat'
Start-Process -FilePath $run -WorkingDirectory $Root -WindowStyle Minimized

Write-Host '[3/3] Memeriksa server, paling lama 3 menit...'
$port = 8000
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Seconds 3
  try { $v = (Get-Content (Join-Path $Root 'data\satpam\config.json') -Raw -ErrorAction Stop | ConvertFrom-Json).web_port; if ($v) { $port = $v } } catch { }
  try {
    $r = Invoke-RestMethod "http://127.0.0.1:$port/api/app-version" -TimeoutSec 3
    if ($r.version) {
      Write-Host ''
      if ([double]$r.version -ge 21) { Write-Host "[SUKSES] CCTV Satpam versi $($r.version) menyala." }
      else { Write-Host "[CADANGAN] Versi baru gagal menyala. CCTV memakai sistem lama (versi $($r.version)) dan tetap bekerja." }
      exit 0
    }
  } catch { }
}
if (Get-Cctv) {
  Write-Host '[BELUM SIAP] Server masih berusaha menyala. Biarkan laptop menyala dan cek lagi dari HP 5 menit lagi.'
} else {
  Write-Host '[GAGAL] Server tidak menyala. Sistem yang paling lama dijalankan sebagai cadangan.'
  Start-Process -FilePath (Join-Path $Root 'run_all.bat') -WorkingDirectory $Root
}
exit 1
