<#
.SYNOPSIS
  Install or refresh the KataGo engine and network under engine\ (see src\gostudy\update.py).
.EXAMPLE
  tools\update.ps1             # first install, or check for a newer release or network
  tools\update.ps1 -Reselect   # benchmark all candidates again and choose afresh
  tools\update.ps1 -Rollback   # switch back to the previous version
#>
param([switch]$Rollback, [switch]$Reselect)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

$py = $null
foreach ($base in @($env:CONDA_ROOT, (Join-Path $env:USERPROFILE 'miniconda3'), (Join-Path $env:USERPROFILE 'anaconda3'))) {
    if ($base -and (Test-Path (Join-Path $base 'envs\go-study\python.exe'))) {
        $py = Join-Path $base 'envs\go-study\python.exe'; break
    }
}
if (-not $py) { throw "conda env 'go-study' not found; create it first (see README)" }

$argv = @('-m', 'gostudy.update')
if ($Rollback) { $argv += '--rollback' }
if ($Reselect) { $argv += '--reselect' }
Push-Location $repo
try { & $py @argv; $code = $LASTEXITCODE } finally { Pop-Location }
exit $code
