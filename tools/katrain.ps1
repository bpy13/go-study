<#
.SYNOPSIS
  Start KaTrain on the engine in engine\current (writes KaTrain's settings first).
.EXAMPLE
  tools\katrain.ps1            # start KaTrain
  tools\katrain.ps1 -Shortcut  # also put a "KaTrain (go-study)" shortcut in the Start menu
#>
param([switch]$Shortcut)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

if ($Shortcut) {
    $dir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $dir 'KaTrain (go-study).lnk'))
    $lnk.TargetPath = Get-GoStudyPython -Windowless
    $lnk.Arguments = '-m gostudy.katrain'
    $lnk.WorkingDirectory = $repo
    $lnk.Description = 'KaTrain on the go-study KataGo engine'
    $lnk.Save()
    Write-Output "Shortcut written: $dir\KaTrain (go-study).lnk"
    exit 0
}
Push-Location $repo
try { & (Get-GoStudyPython) -m gostudy.katrain; $code = $LASTEXITCODE } finally { Pop-Location }
exit $code
