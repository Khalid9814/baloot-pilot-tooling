#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor full check for one PR: review.sh + 5 validators + openapi yaml/json content check vs main.
# usage: bash sup/fullcheck.sh N   (output to stdout; run in background)
set -u
n=$1
A=/home/khalid/work/baloot-autopilot3
W=/home/khalid/work/baloot-platform
cd "$A" && timeout 500 bash sup/review.sh "$n" 2>&1 | sed -n '/NET DIFF/,/files changed/p;/SENSITIVE/,/CHECKS/p;/CHECKS/,$p' | grep -v '^  OK' | awk '!seen[$0]++'
cd "$W" || { echo "FULLCHECK INCOMPLETE: no runner worktree"; exit 1; }
git fetch -q origin main "+pull/$n/head:refs/fullcheck/pr$n" 2>/tmp/fc-fetch-$n.err || { echo "FULLCHECK INCOMPLETE: fetch failed: $(tail -1 /tmp/fc-fetch-$n.err)"; exit 1; }
git checkout -q --detach "refs/fullcheck/pr$n" 2>/tmp/fc-co-$n.err || { echo "FULLCHECK INCOMPLETE: checkout failed: $(tail -1 /tmp/fc-co-$n.err)"; exit 1; }
for v in validate_package_integrity validate_maximum_assurance_100 validate_ten_pass_assurance_100 validate_external_audit_100 validate_traceability; do
  python3 "scripts/$v.py" >/tmp/vo-$n.txt 2>&1; e=$?; echo "VALIDATOR $v $e"; [ $e != 0 ] && tail -5 /tmp/vo-$n.txt
done
node -e "require('yaml').parse(require('fs').readFileSync('contracts/api_surface.openapi.yaml','utf8'),{uniqueKeys:true});console.log('yaml uniqueKeys ok')" 2>&1 | tail -2
git show "$(git merge-base origin/main HEAD)":contracts/api_surface.openapi.json > /tmp/oa-main.json
python3 - "$n" <<'EOF'
import json,sys
a=json.load(open('/tmp/oa-main.json'));b=json.load(open('contracts/api_surface.openapi.json'))
lost=[]
def d(x,y,p):
  if type(x)!=type(y): lost.append(('TYPE',p));return
  if isinstance(x,dict):
    for k in x:
      if k not in y: lost.append(('LOST',p+'/'+k))
      else: d(x[k],y[k],p+'/'+k)
  elif isinstance(x,list):
    for e in x:
      if not isinstance(e,(dict,list)) and e not in y: lost.append(('LOSTITEM',p,str(e)[:40]))
    if len(x)==len(y):
      for i,(u,v) in enumerate(zip(x,y)):
        if isinstance(u,(dict,list)): d(u,v,p+'/%d'%i)
  elif x!=y and not p.endswith('/description') and not p.endswith('operation_count'): lost.append(('CHG',p,str(x)[:40],str(y)[:40]))
d(a,b,'')
print('OPENAPI JSON vs merge-base: %d non-additive changes' % len(lost))
for o in lost[:15]: print('  ',o)
EOF
git diff --numstat origin/main...HEAD -- contracts/api_surface.openapi.json | sed 's/^/JSON numstat /'
git checkout -q --detach origin/main
echo "FULLCHECK COMPLETE"
