slot_checks() { # head, required JSON: one authoritative inventory for all early decisions
  R=$R bash "$D/sup/checks-judge.sh" "$1" > "$W/checks-current.tsv" || return 2
  python3 - "$D/sup" "$W/checks-current.tsv" "$2" "$S" "$1" "${pr:-}" <<'CHECKS'
import csv,json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from merge_slot import inventory_summary
try:
    text=Path(sys.argv[2]).read_text()
    required=json.loads(sys.argv[3])
    bad,noncancelled,green=inventory_summary(text,required,state=sys.argv[4],head=sys.argv[5],pr=int(sys.argv[6]) if sys.argv[6] else None)
    print(bad,noncancelled,str(green).lower())
except (OSError,ValueError,TypeError,csv.Error) as error:
    print('early CI evidence unreadable: '+str(error),file=sys.stderr);sys.exit(2)
CHECKS
}
slot_findings_inventory() { # pr, judged head, output; count and evidence consume these same pages
  local pages
  pages=$(gh api "repos/$R/pulls/$1/comments?per_page=100" --paginate --slurp) || return 2
  printf '%s\n' "$pages" | jq -e --arg head "$2" 'if type=="array" and all(.[]; type=="array") then [.[][] | select(.in_reply_to_id == null and .original_commit_id==$head)] else error("incomplete finding pages") end' > "$3"
}
slot_findings_evidence() { # pr, judged head, complete inventory
  printf 'Findings on exact head %s (bounded body excerpt):\n' "$2"
  jq -r '.[] | "### \(.path):\(.line // .original_line) (comment \(.id))\n\(.body)\n"' "$3" > "$3.excerpt" || return 2
  head -c 12000 "$3.excerpt"
  printf '\nComplete finding index; retrieve any omitted text with the named command:\n'
  jq -r --arg repo "$R" '.[] | "- \(.path):\(.line // .original_line) comment \(.id): gh api repos/\($repo)/pulls/comments/\(.id)"' "$3"
}
