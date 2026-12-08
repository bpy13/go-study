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
. (Join-Path $PSScriptRoot 'common.ps1')
$py = Get-GoStudyPython

$argv = @('-m', 'gostudy.update')
if ($Rollback) { $argv += '--rollback' }
if ($Reselect) { $argv += '--reselect' }
Push-Location $repo
try { & $py @argv; $code = $LASTEXITCODE } finally { Pop-Location }
exit $code
