<#
.SYNOPSIS
  The same steps as .github/workflows (lint, format check, tests), in the same order. Run before every push.
#>
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$py = Get-GoStudyPython
$steps = @(
    @('-m', 'ruff', 'check', '.'),
    @('-m', 'ruff', 'format', '--check', '.'),
    @('-m', 'pytest', '-q')
)
Push-Location $repo
try {
    foreach ($s in $steps) {
        Write-Host "==> python $($s -join ' ')"
        & $py @s
        if ($LASTEXITCODE -ne 0) { Write-Host "check FAILED at: $($s -join ' ')"; exit $LASTEXITCODE }
    }
} finally { Pop-Location }
Write-Host 'check PASSED'
