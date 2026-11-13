# net-failover.ps1 v1 - Claude 2026-11-06, owner approval #1527 c6694025121 («الاثنين، ابدأ بسكنانا»).
# Runs every minute (scheduled task BalootNetFailover, user Ghala, no admin). When sknana's direct internet fails
# twice in a row and the khalidWorks relay (WSL tunnel 127.0.0.1:3128) answers, it points the USER Windows proxy
# (WinINet, HKCU) at the relay, after saving the original values. When direct internet answers 3 times in a row it
# restores the saved values exactly. It never touches machine-wide/WinHTTP settings and never runs while the owner
# has a different proxy configured (it then only logs).
$ErrorActionPreference = 'Stop'
$dir   = 'C:\Users\Public'
$state = Join-Path $dir 'net-failover-state.json'
$saved = Join-Path $dir 'net-failover-saved.json'
$log   = Join-Path $dir 'net-failover.log'
$relay = '127.0.0.1:3128'
$key   = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
function L($m) { Add-Content -Path $log -Value "$(Get-Date -Format o) $m" }
function Probe([string]$proxy) {
  try {
    if ($proxy) { $null = Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 -Proxy "http://$proxy" -Uri 'https://api.github.com/' }
    else {
      $req = [System.Net.HttpWebRequest]::Create('https://api.github.com/'); $req.Proxy = $null; $req.Timeout = 8000
      $req.UserAgent = 'baloot-net-failover'; $resp = $req.GetResponse(); $resp.Close()
    }
    return $true
  } catch [System.Net.WebException] {
    # an HTTP error status still proves connectivity
    if ($_.Exception.Response) { return $true }
    return $false
  } catch { return $false }
}
function Notify-ProxyChange {
  $sig = '[DllImport("wininet.dll", SetLastError=true)] public static extern bool InternetSetOption(System.IntPtr h, int o, System.IntPtr b, int l);'
  $t = Add-Type -MemberDefinition $sig -Name WinInetNF -Namespace Baloot -PassThru -ErrorAction SilentlyContinue
  if ($t) { [void]$t::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0); [void]$t::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0) }
}
try {
  $s = if (Test-Path $state) { Get-Content $state -Raw | ConvertFrom-Json } else { [pscustomobject]@{ mode = 'direct'; fails = 0; oks = 0 } }
  $cur = Get-ItemProperty $key
  $direct = Probe ''
  if ($direct) { $s.oks = [int]$s.oks + 1; $s.fails = 0 } else { $s.fails = [int]$s.fails + 1; $s.oks = 0 }
  if ($s.mode -eq 'direct' -and $s.fails -ge 2) {
    $ownerProxy = ($cur.ProxyEnable -eq 1 -and $cur.ProxyServer -and $cur.ProxyServer -ne $relay) -or $cur.AutoConfigURL
    if ($ownerProxy) { L "direct down ($($s.fails)) but the owner's own proxy/PAC is configured; not changing anything" }
    elseif (Probe $relay) {
      [pscustomobject]@{ ProxyEnable = $cur.ProxyEnable; ProxyServer = $cur.ProxyServer; ProxyOverride = $cur.ProxyOverride } | ConvertTo-Json | Set-Content $saved
      Set-ItemProperty $key -Name ProxyServer -Value $relay
      Set-ItemProperty $key -Name ProxyOverride -Value '<local>;localhost;127.*;192.168.*;10.*'
      Set-ItemProperty $key -Name ProxyEnable -Value 1
      Notify-ProxyChange
      $s.mode = 'relay'; L "SWITCHED to relay $relay after $($s.fails) failed direct probes (original saved)"
    } else { L "direct down ($($s.fails)) and relay down; nothing to switch to" }
  } elseif ($s.mode -eq 'relay' -and $s.oks -ge 3) {
    if (Test-Path $saved) {
      $o = Get-Content $saved -Raw | ConvertFrom-Json
      Set-ItemProperty $key -Name ProxyEnable -Value ([int]$o.ProxyEnable)
      if ($null -ne $o.ProxyServer) { Set-ItemProperty $key -Name ProxyServer -Value ([string]$o.ProxyServer) }
      if ($null -ne $o.ProxyOverride) { Set-ItemProperty $key -Name ProxyOverride -Value ([string]$o.ProxyOverride) }
      Notify-ProxyChange; Remove-Item $saved -Force
      L "RESTORED original proxy settings after $($s.oks) direct successes"
    } else { L "ERROR relay mode but no saved settings file; leaving settings as they are" }
    $s.mode = 'direct'
  } elseif ($s.mode -eq 'relay' -and -not (Probe $relay) -and -not $direct) {
    L "relay mode but relay is down too (direct fails=$($s.fails))"
  }
  $s | ConvertTo-Json | Set-Content $state
} catch { L "ERROR $($_.Exception.Message)" }
