<#
.SYNOPSIS
  Start the review server for the phone page (port 8030) in the background, or stop it.
.EXAMPLE
  tools\serve.ps1          # start it detached (no window); the token is in local.json
  tools\serve.ps1 -Stop    # stop the server this script started
  tools\serve.ps1 -Status  # say whether it runs
#>
param([switch]$Stop, [switch]$Status, [switch]$Foreground)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$pidFile = Join-Path $repo 'local\server.pid'
$running = $null
if (Test-Path $pidFile) {
    $old = [int](Get-Content $pidFile -Raw)
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$old" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -match 'gostudy\.server') { $running = $old }
}

if ($Status) {
    if ($running) { Write-Output "review server runs (pid $running) on port 8030" } else { Write-Output 'review server is not running' }
    exit 0
}
if ($Stop) {
    if (-not $running) { Write-Output 'review server is not running'; Remove-Item $pidFile -ErrorAction SilentlyContinue; exit 0 }
    # its engine (katago) is a child: stop the tree of this one pid
    & taskkill.exe /PID $running /T /F | Out-Null
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    Write-Output "review server stopped (pid $running)"
    exit 0
}
if ($Foreground) {
    # Used by service.json: svc.ps1 runs this and waits, so the server's life is this process's life.
    if ($running) { Write-Output "review server already runs (pid $running)"; exit 1 }
    $null = New-Item -ItemType Directory -Force (Join-Path $repo 'local')
    $p = Start-Process -FilePath (Get-GoStudyPython -Windowless) -ArgumentList '-m', 'gostudy.server' `
        -WorkingDirectory $repo -WindowStyle Hidden -PassThru
    Set-Content -Path $pidFile -Value $p.Id -Encoding ascii
    $p.WaitForExit()
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    exit $p.ExitCode
}
if ($running) { Write-Output "review server already runs (pid $running)"; exit 0 }

$null = New-Item -ItemType Directory -Force (Join-Path $repo 'local')
$proc = Start-Process -FilePath (Get-GoStudyPython -Windowless) -ArgumentList '-m', 'gostudy.server' `
    -WorkingDirectory $repo -WindowStyle Hidden -PassThru
Set-Content -Path $pidFile -Value $proc.Id -Encoding ascii
Write-Output "review server started (pid $($proc.Id)) on port 8030; log: logs\server.log; token: local.json"
