#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Two Baloot self-hosted runners on khalidWorks (label baloot-local). Registration token never printed.
# Owner decision 2026-11-03: CI light jobs run on our own machine; سكنانا (WSL) proved too slow.
set -u
base=/home/khalid/work/baloot-runners
mkdir -p "$base"
cd "$base"
ver=2.338.2
tgz="actions-runner-linux-x64-$ver.tar.gz"
[ -f "$tgz" ] || curl -sSfL -o "$tgz" "https://github.com/actions/runner/releases/download/v$ver/$tgz" || { echo "download failed"; exit 1; }
for n in 1 2; do
  d="$base/kw-$n"
  mkdir -p "$d"; cd "$d"
  [ -f config.sh ] || tar -xzf "$base/$tgz"
  if [ ! -f .runner ]; then
    T=$(gh api -X POST repos/Khalid9814/baloot-platform/actions/runners/registration-token -q .token)
    if ./config.sh --unattended --url https://github.com/Khalid9814/baloot-platform --token "$T" --name "baloot-kw-$n" \
         --labels baloot-local --work _work --replace > "$base/config-$n.log" 2>&1; then echo "configured baloot-kw-$n"
    else echo "config FAILED baloot-kw-$n: $(grep -v '^\s*$' "$base/config-$n.log" | tail -1 | cut -c1-160)"; fi
    unset T
  fi
  if ! pgrep -f "$d/bin/Runner.Listener" > /dev/null; then
    setsid nohup ./run.sh > "$base/run-$n.log" 2>&1 < /dev/null &
    echo "started baloot-kw-$n"
  fi
  cd "$base"
done
