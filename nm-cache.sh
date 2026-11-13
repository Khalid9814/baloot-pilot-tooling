#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Shared node_modules cache (supervisor 2026-10-30, owner approved «اعتمد»). Measured on this machine (load ~17): `npm ci` = 76 s wall,
# 80 CPU-s, 1.9 GB RSS, 82k files written; hard-linked copy of a ready tree = 5-10 s wall, 2 CPU-s.
# Usage: nm-cache.sh <project-dir> <name: root|admin-web>
#  - key = sha256(node version + package-lock.json); entry = $CACHE/<name>-<key>/ (node_modules + READY)
#  - hit : hard-link copy (cp -al); for root run what npm ci would have run after installing: `npm run db:generate` (postinstall; on current main it
#          writes server/generated/prisma inside the repo, older schemas wrote node_modules/.prisma which is therefore never shared) and `npm run prepare`
#          (lefthook hooks, same as a plain npm ci).
#  - miss: normal `npm ci` (exactly today's behaviour), then publish a full COPY (not links) with every file read-only, so an in-place write by any
#          consumer fails loudly (EACCES) instead of silently corrupting the cache
#  - any problem on the hit path falls back to a normal `npm ci`; a cache problem can never fail a run by itself.
set -u
dir=$(cd "${1:?project dir}" && pwd); name=${2:?name}
CACHE=${BALOOT_NM_CACHE:-/home/khalid/work/baloot-cache/node_modules}; KEEP=3
lock="$dir/package-lock.json"
[ -f "$lock" ] || { echo "nm-cache: no package-lock.json in $dir" >&2; exit 2; }
key=$(printf '%s %s' "$(node -v)" "$(sha256sum "$lock" | cut -d' ' -f1)" | sha256sum | cut -c1-20)
entry="$CACHE/$name-$key"; mkdir -p "$CACHE"

install_plain() { rm -rf "$dir/node_modules"; (cd "$dir" && npm ci --prefer-offline --no-audit --no-fund); }

if [ -f "$entry/READY" ]; then
  rm -rf "$dir/node_modules"
  ok=0
  # deep review 2026-11-08: readers hold a SHARED lock while copying; pruners need it EXCLUSIVE, so an entry is never deleted mid-copy
  exec 6> "$entry.rlock"; flock -s -w 120 6 || true
  if [ -f "$entry/READY" ] && cp -al "$entry/node_modules" "$dir/node_modules" 2>/dev/null; then
    ok=1
    if [ "$name" = root ]; then
      rm -rf "$dir/node_modules/.prisma"
      (cd "$dir" && npm run -s db:generate > /dev/null 2>&1) || ok=0
      [ -x "$dir/node_modules/.bin/vitest" ] || ok=0
      # the regenerated client must really exist (current layout or the older node_modules layout), otherwise do not trust the hit
      if [ -z "$(ls -A "$dir/server/generated/prisma" 2>/dev/null)" ] && [ -z "$(ls -A "$dir/node_modules/.prisma/client" 2>/dev/null)" ]; then ok=0; fi
      (cd "$dir" && npm run -s prepare > /dev/null 2>&1) || true
    fi
  fi
  exec 6>&-
  if [ "$ok" = 1 ]; then touch "$entry/used" 2>/dev/null; echo "$key" > "$dir/node_modules/.baloot-lock-key" 2>/dev/null; echo "nm-cache: HIT $name-$key (hard-linked)"; exit 0; fi
  echo "nm-cache: hit path failed, falling back to npm ci" >&2
fi

install_plain || exit 1
# Lesson 84 (Aqar transfer item 3): stamp the tree with the lock key it was installed for; gate.sh re-syncs when they differ.
echo "$key" > "$dir/node_modules/.baloot-lock-key" 2>/dev/null

# publish (best effort; only one publisher per key, nobody waits for it)
exec 8> "$CACHE/$name-$key.lock"
if flock -n 8 && [ ! -f "$entry/READY" ]; then
  tmp="$entry.tmp.$$"; rm -rf "$tmp"; mkdir -p "$tmp"
  if cp -a "$dir/node_modules" "$tmp/node_modules" 2>/dev/null; then
    rm -rf "$tmp/node_modules/.prisma" "$tmp/node_modules/.baloot-lock-key"
    find "$tmp/node_modules" -type f -exec chmod a-w {} + 2>/dev/null
    touch "$tmp/READY"; rm -rf "$entry"; mv "$tmp" "$entry" && echo "nm-cache: published $name-$key"
  else rm -rf "$tmp"; fi
fi
# keep the newest $KEEP entries per name
# deep review 2026-11-08: evict by LAST USE (the "used" stamp), and only when no reader holds the entry
for d in "$CACHE/$name-"*/; do [ -d "$d" ] || continue; d=${d%/}; u="$d/used"; [ -e "$u" ] || u="$d"; echo "$(stat -c %Y "$u") $d"; done \
  | sort -rn | tail -n +$((KEEP + 1)) | while read -r _ old; do
    ( exec 6> "$old.rlock"; flock -xn 6 && rm -rf "$old" ); done
exit 0
