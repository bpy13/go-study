<#
.SYNOPSIS
  Register (or remove) the weekly update: Sundays 04:00, current user, no window.
.EXAMPLE
  tools\schedule.ps1            # register "go-study-update"
  tools\schedule.ps1 -Remove    # turn the weekly run off
  tools\schedule.ps1 -Run       # run it now through Task Scheduler (a dry run of the schedule)
#>
param([switch]$Remove, [switch]$Run)
$ErrorActionPreference = 'Stop'
$name = 'go-study-update'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; Write-Output "Removed $name"; exit 0 }
if ($Run) { Start-ScheduledTask -TaskName $name; Write-Output "Started $name; see logs\update.log"; exit 0 }

$update = Join-Path $PSScriptRoot 'update.ps1'
$user = "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 3) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -StartWhenAvailable
Register-ScheduledTask -TaskName $name -Force `
    -Action (New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -File `"$update`"" -WorkingDirectory (Split-Path -Parent $PSScriptRoot)) `
    -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 4:00AM) `
    -Principal (New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited) `
    -Settings $settings `
    -Description 'go-study: weekly KataGo, network and KaTrain update (tools\update.ps1)' | Out-Null
Write-Output "Registered ${name}: Sundays 04:00 for $user"
