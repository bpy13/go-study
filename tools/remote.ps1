<#
.SYNOPSIS
  Make the phone page reachable away from home with https and no Tailscale app on the phone, or turn that off.
.DESCRIPTION
  Uses `tailscale funnel` (a public https address; the access token is the only lock, with a lock-out
  after ten wrong tokens): port 10000 (the -Port setting; Funnel allows 443, 8443 and 10000) of this
  PC's Tailscale name, passed to the review server on 127.0.0.1:8030. Once the new address answers,
  the older tailnet-only route on port 8453 is switched off. Only these ports are touched: other
  serve or funnel entries on the PC (443, 8443) stay as they are. Tailscale keeps the setting across
  restarts.
.EXAMPLE
  tools\remote.ps1          # turn it on and print the address to open on the phone
  tools\remote.ps1 -Status  # print the address, or say it is off
  tools\remote.ps1 -Off     # turn it off
#>
param([switch]$Off, [switch]$Status, [int]$Port = 10000, [int]$OldPort = 8453)
$ErrorActionPreference = 'Stop'
if ($Port -notin 443, 8443, 10000) { throw 'Funnel allows only ports 443, 8443 and 10000' }
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path $ts)) { throw 'Tailscale is not installed on this PC (tailscale.com/download), see README' }

function Get-PageUrl {
    $st = & $ts status --json | ConvertFrom-Json
    if ($st.BackendState -ne 'Running') { throw "Tailscale is not signed in on this PC (state: $($st.BackendState))" }
    $name = $st.Self.DNSName.TrimEnd('.')
    if (-not $name) { throw 'this PC has no Tailscale name: turn on MagicDNS in the Tailscale admin page' }
    return "https://${name}:$Port/"
}

function Get-Entry([int]$p) {
    $cfg = & $ts serve status --json | ConvertFrom-Json
    if (-not ($cfg -and $cfg.TCP -and $cfg.TCP.PSObject.Properties.Name -contains "$p")) { return $null }
    return $cfg
}

function Test-Funnel {
    $cfg = Get-Entry $Port
    if (-not $cfg -or -not $cfg.AllowFunnel) { return $false }
    return [bool]($cfg.AllowFunnel.PSObject.Properties | Where-Object { $_.Name -like "*:$Port" -and $_.Value })
}

if ($Off) {
    if (Test-Funnel) { & $ts funnel --https=$Port off | Out-Null }
    Write-Output "phone page over the public funnel: off (port $Port)"
    exit 0
}
$url = Get-PageUrl
if ($Status) {
    if (Test-Funnel) { Write-Output "phone page over the public funnel: on, $url" } else { Write-Output 'phone page over the public funnel: off' }
    exit 0
}
if ((Get-Entry $Port) -and -not (Test-Funnel)) { throw "port $Port is already used by another tailscale serve entry: not touching it" }
if (-not (Test-Funnel)) {
    & $ts funnel --bg --yes --https=$Port http://127.0.0.1:8030 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "tailscale funnel failed (exit $LASTEXITCODE)" }
}
# Switch off the older tailnet-only route once the new address answers (a 401 or 200 from the page).
$ok = $false
try { $ok = (Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 20).StatusCode -eq 200 } catch { }
if ($ok) {
    $old = Get-Entry $OldPort
    if ($old -and -not ($old.AllowFunnel -and $old.AllowFunnel.PSObject.Properties | Where-Object { $_.Name -like "*:$OldPort" -and $_.Value })) {
        & $ts serve --https=$OldPort off | Out-Null
    }
} else {
    Write-Warning "the funnel address did not answer yet from this PC; the old tailnet route on port $OldPort is left on"
}
Write-Output "phone page over the public funnel: on. On the phone (no Tailscale needed), open $url and enter the access token"
