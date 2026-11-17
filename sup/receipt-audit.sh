#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# READ-ONLY receipt audit for PRs behind tracker rows marked RECEIPT UNVERIFIED (supervisor, owner order 2026-11-01).
set -uo pipefail
R=Khalid9814/baloot-platform
out=/tmp/receipt-audit.tsv
: > "$out"
for n in 1502 1503 1508 1520 1534 1540 1542 1561 1572 1579 1585 1590 1592 1594 1602 1608 1609 1610 1611 1612 1614 1615 1616 1618 1619 1625 1626 1627 1629 1630 1633 1634 1636 1637 1638 1639 1640 1641 1642 1643 1645 1646 1647 1648 1649 1650 1652 1656 1657 1658 1659 1668 1671 1673 1708; do
  j=$(gh pr view "$n" -R "$R" --json state,mergedAt,mergeCommit,commits,comments 2>/dev/null) || { printf '%s\tERR\n' "$n" >> "$out"; continue; }
  echo "$j" | python3 -c '
import json,sys,re
n=sys.argv[1]; d=json.load(sys.stdin)
state=d.get("state"); merged=(d.get("mergedAt") or "")[:16]
mc=((d.get("mergeCommit") or {}).get("oid") or "")[:7]
commits=[c.get("oid","") for c in d.get("commits",[])]
last=commits[-1][:7] if commits else ""
recs=[]
for c in d.get("comments",[]):
    b=c.get("body","")
    for m in re.finditer(r"REVIEWER RECEIPT\s+([0-9a-f]{7,40})\s*:\s*([A-Z ]+)",b):
        recs.append((m.group(1)[:7],m.group(2).strip(),(c.get("author") or {}).get("login","?")))
passes=[r for r in recs if r[1].startswith("PASS")]
match=[r for r in passes if r[0]==last or any(r[0]==x[:7] for x in commits[-3:])]
verdict="PASS_ON_FINAL" if match else ("PASS_EARLIER_HEAD" if passes else ("NO_PASS_ONLY_"+"/".join(sorted({r[1] for r in recs})) if recs else "NO_RECEIPT"))
print("\t".join([n,state,merged,"merge="+mc,"last="+last,verdict,";".join(f"{a}:{b}:{u}" for a,b,u in recs[-3:])]))
' "$n" >> "$out"
done
sort -n "$out" | sed -n '1,80p'
