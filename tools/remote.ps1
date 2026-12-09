<#
.SYNOPSIS
  Make the phone page reachable away from home over Tailscale, with https, or turn that off.
.DESCRIPTION
  Uses `tailscale serve` (private to your own Tailscale devices; never `funnel`, which is public):
  https on port 8453 (the -Port setting) of this PC's Tailscale name, passed to the review server on 127.0.0.1:8030.
  Only this one port is touched: other serve or funnel entries on the PC stay as they are.
  Tailscale keeps the setting across restarts. The page still asks for the access token.
.EXAMPLE
  tools\remote.ps1          # turn it on and print the address to open on the phone
  tools\remote.ps1 -Status  # print the address, or say it is off
  tools\remote.ps1 -Off     # turn it off
#>
param([switch]$Off, [switch]$Status, [int]$Port = 8453)
$ErrorActionPreference = 'Stop'
$port = $Port
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path $ts)) { throw 'Tailscale is not installed on this PC (tailscale.com/download), see README' }

function Get-PageUrl {
    $st = & $ts status --json | ConvertFrom-Json
    if ($st.BackendState -ne 'Running') { throw "Tailscale is not signed in on this PC (state: $($st.BackendState))" }
    $name = $st.Self.DNSName.TrimEnd('.')
    if (-not $name) { throw 'this PC has no Tailscale name: turn on MagicDNS in the Tailscale admin page' }
    return "https://${name}:$port/"
}

function Test-Serving {
    $cfg = & $ts serve status --json | ConvertFrom-Json
    return [bool]($cfg -and $cfg.TCP -and $cfg.TCP.PSObject.Properties.Name -contains "$port")
}

if ($Off) {
    if (Test-Serving) { & $ts serve --https=$port off | Out-Null }
    Write-Output "phone page over Tailscale: off (port $port)"
    exit 0
}
$url = Get-PageUrl
if ($Status) {
    if (Test-Serving) { Write-Output "phone page over Tailscale: on, $url" } else { Write-Output 'phone page over Tailscale: off' }
    exit 0
}
if (-not (Test-Serving)) {
    & $ts serve --bg --yes --https=$port http://127.0.0.1:8030 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "tailscale serve failed (exit $LASTEXITCODE)" }
}
Write-Output "phone page over Tailscale: on. On the phone, with Tailscale on, open $url"
