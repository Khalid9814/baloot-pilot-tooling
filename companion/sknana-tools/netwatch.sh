#!/bin/bash
# netwatch.sh — runs ON sknana (WSL). Owner 2026-11-05: sknana sometimes loses internet "مدري ليه".
# Root-cause first: every 30 s record, from BOTH WSL and Windows, which layer fails (LAN to khalidWorks,
# router, raw internet IP, DNS, HTTPS to github). Only state CHANGES are logged, with a full snapshot,
# and the log is copied to khalidWorks so the cause is visible even while sknana is offline from DC.
d=/home/khalid/work/codex-tasks
exec 9>$d/.netwatch.lock; flock -n 9 || exit 0
R=khalid@192.168.100.100; K=/home/khalid/.ssh/id_ed25519_khalidworks
SCP="scp -q -i $K -P 2222 -o BatchMode=yes -o ConnectTimeout=8"
log=$d/netwatch.log; prev=""
probe() {
  lan=$(timeout 5 bash -c 'exec 3<>/dev/tcp/192.168.100.100/2222' 2>/dev/null && echo up || echo DOWN)
  gw=$(ip route | awk '/default/{print $3; exit}')
  ipnet=$(timeout 5 bash -c 'exec 3<>/dev/tcp/1.1.1.1/443' 2>/dev/null && echo up || echo DOWN)
  dns=$(timeout 5 getent hosts github.com >/dev/null && echo up || echo DOWN)
  https=$(timeout 8 curl -sS -o /dev/null -w '%{http_code}' https://api.github.com 2>/dev/null || echo DOWN)
  win=$(timeout 15 powershell.exe -NoProfile -Command "\$r=Test-NetConnection 1.1.1.1 -Port 443 -WarningAction SilentlyContinue; if(\$r.TcpTestSucceeded){'up'}else{'DOWN'}" 2>/dev/null | tr -d '\r')
  windns=$(timeout 15 powershell.exe -NoProfile -Command "try{[void][System.Net.Dns]::GetHostAddresses('github.com');'up'}catch{'DOWN'}" 2>/dev/null | tr -d '\r')
  echo "lan=$lan wsl_ip=$ipnet wsl_dns=$dns wsl_https=$https win_ip=${win:-?} win_dns=${windns:-?} gw=$gw"
}
while :; do
  s=$(probe)
  if [ "$s" != "$prev" ]; then
    { echo "$(date -u +%FT%TZ) $s"
      if printf '%s' "$s" | grep -q DOWN; then
        echo "  resolv.conf: $(grep -v '^#' /etc/resolv.conf | tr '\n' ' ')"
        echo "  routes: $(ip route | tr '\n' ';')"
        echo "  win adapters: $(timeout 15 powershell.exe -NoProfile -Command "Get-NetAdapter | ? Status -ne 'Disabled' | % { \$_.Name+':'+\$_.Status+':'+\$_.LinkSpeed }" 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
      fi; } >> $log
    prev=$s
    $SCP $log $R:$d/sknana-netwatch.log 2>/dev/null
  fi
  sleep 30
done
