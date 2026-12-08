# Shared by the tools\*.ps1 entry points (dot-sourced): finds the go-study conda env's python.
$repo = Split-Path -Parent $PSScriptRoot
function Get-GoStudyPython([switch]$Windowless) {
    $exe = if ($Windowless) { 'pythonw.exe' } else { 'python.exe' }
    foreach ($base in @($env:CONDA_ROOT, (Join-Path $env:USERPROFILE 'miniconda3'), (Join-Path $env:USERPROFILE 'anaconda3'))) {
        if ($base -and (Test-Path (Join-Path $base "envs\go-study\$exe"))) { return (Join-Path $base "envs\go-study\$exe") }
    }
    throw "conda env 'go-study' not found; create it first (see README)"
}
