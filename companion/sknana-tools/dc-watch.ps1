# dc-watch.ps1 v5.1 - Claude 2026-11-07. Owner: sknana must stay reachable; fix the cause, not the symptom.
# Runs every minute (scheduled task BalootDCWatch).
# Root causes found 2026-11-07 01:22-01:45Z (device offline although "net OK"):
#  (a) DC Remote connects to https://mcp.desktopcommander.app; v4 probed raw.githubusercontent.com instead;
#  (b) v4 probes used Invoke-WebRequest, which follows the WinINet proxy that net-failover.ps1 may point at the
#      relay, so "direct=True" could be false; Node (DC) ignores WinINet and needs HTTPS_PROXY + NODE_USE_ENV_PROXY=1;
#  (c) v4 acted only on the cmdlink flag, so when DC exited ("Device startup failed: fetch failed") nothing restarted it.
# v5: probe the real DC host with an EMPTY proxy (true direct) and via the relay; self-heal when no DC process runs
# (at most one launch per 3 minutes); the cmdlink flag still forces a restart.
$flag  = 'C:\Users\Public\restart-dc.flag'
$out   = 'C:\Users\Public\restart-dc.out'
$llog  = 'C:\Users\Public\dc-launch.log'
$stamp = 'C:\Users\Public\dc-watch.last-launch'
$relay = 'http://127.0.0.1:3128'
$dcUrl = 'https://mcp.desktopcommander.app/'
$launcher = 'C:\Users\Ghala\AppData\Local\DesktopCommander\Remote\DesktopCommander-Remote.cmd'
function L($m) { Add-Content -Path $out -Value "$(Get-Date -Format o) $m" }
function Probe([string]$url, [string]$proxy) {
  try {
    $r = [System.Net.HttpWebRequest]::Create($url); $r.Timeout = 8000; $r.Method = 'HEAD'
    if ($proxy) { $r.Proxy = New-Object System.Net.WebProxy($proxy) } else { $r.Proxy = [System.Net.GlobalProxySelection]::GetEmptyWebProxy() }
    $resp = $r.GetResponse(); $resp.Close(); return $true
  } catch [System.Net.WebException] {
    # an HTTP error status still proves the host was reached
    if ($_.Exception.Response) { $_.Exception.Response.Close(); return $true }; return $false
  } catch { return $false }
}
function DcProcs { @(Get-CimInstance Win32_Process | Where-Object {
  $_.ProcessId -ne $PID -and $_.CommandLine -match 'desktop-commander|DesktopCommander-Remote|DesktopCommanderMCP/main/scripts/remote' -and $_.CommandLine -notmatch 'dc-watch' }) }

$forced = Test-Path $flag
$procs = DcProcs
$nodeAlive = @($procs | Where-Object { $_.Name -eq 'node.exe' }).Count -gt 0
# a leftover node.exe is not health: the launcher log after the last launch must not show a failed/stopped device
$deadLog = $false; if (Test-Path $llog) { $deadLog = [bool](Get-Content $llog -Tail 40 -ErrorAction SilentlyContinue | Select-String -Quiet -Pattern 'Device startup failed|stopped unexpectedly|Device shutdown complete') }
if ($deadLog) { $nodeAlive = $false }
if (-not $forced -and $nodeAlive) { exit 0 }
if (-not $forced -and (Test-Path $stamp) -and ((Get-Date) - (Get-Item $stamp).LastWriteTime).TotalMinutes -lt 3) { exit 0 }
if (-not (Test-Path $launcher)) { L "NO LAUNCHER $launcher"; exit 2 }

Set-Content -Path $out -Value "$(Get-Date -Format o) start v5.1 forced=$forced nodeAlive=$nodeAlive deadLog=$deadLog pid=$PID user=$env:USERNAME"
try {
  Remove-Item $flag -Force -ErrorAction SilentlyContinue
  foreach ($x in $procs) { L "stop $($x.ProcessId) $($x.Name)"; Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 3
  $direct = Probe $dcUrl ''
  $viaRelay = Probe $dcUrl $relay
  $nodeVer = try { (& 'C:\Program Files\nodejs\node.exe' --version) 2>$null } catch { 'unknown' }
  L "probe $dcUrl direct=$direct relay=$viaRelay node=$nodeVer"
  if (-not $direct -and $viaRelay) {
    $env:HTTPS_PROXY = $relay; $env:HTTP_PROXY = $relay; $env:NODE_USE_ENV_PROXY = '1'; $env:NO_PROXY = 'localhost,127.0.0.1'
    $env:npm_config_proxy = $relay; $env:npm_config_https_proxy = $relay
    L "launching via relay proxy (NODE_USE_ENV_PROXY=1)"
  } elseif (-not $direct) { L "WARNING neither direct nor relay reaches $dcUrl; launching anyway" }
  Set-Content -Path $llog -Value "$(Get-Date -Format o) launcher start (v5 direct=$direct relay=$viaRelay)"
  Set-Content -Path $stamp -Value (Get-Date -Format o)
  Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', "`"`"$launcher`" >> `"$llog`" 2>&1`"" -WindowStyle Minimized
  Start-Sleep -Seconds 40
  DcProcs | ForEach-Object { L "now $($_.ProcessId) $($_.Name) $($_.CreationDate)" }
  L "launcher log tail:"; Get-Content $llog -Tail 12 -ErrorAction SilentlyContinue | ForEach-Object { L "  | $_" }
  L "end"
} catch { L "ERROR $($_.Exception.Message)" }
