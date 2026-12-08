<#
.SYNOPSIS
  Start the review server at every sign-in (Task Scheduler, current user, no window), or remove that.
.EXAMPLE
  tools\autostart.ps1            # register "go-study-serve": runs tools\serve.ps1 at sign-in
  tools\autostart.ps1 -Remove    # turn it off
  tools\autostart.ps1 -Run       # start it now through Task Scheduler
#>
param([switch]$Remove, [switch]$Run)
$ErrorActionPreference = 'Stop'
$name = 'go-study-serve'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; Write-Output "Removed $name"; exit 0 }
if ($Run) { Start-ScheduledTask -TaskName $name; Write-Output "Started $name; check with tools\serve.ps1 -Status"; exit 0 }

$serve = Join-Path $PSScriptRoot 'serve.ps1'
$user = "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Force `
    -Action (New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -File `"$serve`"" -WorkingDirectory (Split-Path -Parent $PSScriptRoot)) `
    -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $user) `
    -Principal (New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited) `
    -Settings $settings `
    -Description 'go-study: review server for the phone page at sign-in (tools\serve.ps1)' | Out-Null
Write-Output "Registered ${name}: at sign-in of $user"
