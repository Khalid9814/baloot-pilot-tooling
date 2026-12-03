#!/bin/bash
# shellcheck shell=bash

needsfix_intake() {
  local listing pr meta record issue sha candidate_sha status select_rc
  local dir=$STATE/needs-fix
  listing=$(gh pr list -R "$REPO" --state open --limit 1000 \
    --json number,labels,headRefOid 2>"$STATE/needs-fix-query.err") || {
    log "needs-fix discovery failed; refusing ready work"; return 2;
  }
  [ -n "$listing" ] || listing='[]'
  local list_file=$RUNS/needs-fix-pr-list.json
  printf '%s' "$listing" > "$list_file" || { log "needs-fix candidate list write failed; refusing ready work"; return 2; }
  local selection_file=$RUNS/needs-fix-selected.tsv
  python3 -I -B - "$ENGINE" "$list_file" "$dir" "$L_NEEDS_FIX" > "$selection_file" <<'PY'
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(sys.argv[1]) / 'sup' / 'engine'))
from tooling_pilot import select_needs_fix_candidate
_, list_path, records_dir, label = sys.argv[1:]
rows = json.loads(pathlib.Path(list_path).read_text(encoding='utf-8'))
selected = select_needs_fix_candidate(rows, records_dir, label)
if selected is not None:
    number, sha = selected
    print(f'{number}\t{sha}')
PY
  select_rc=$?
  [ "$select_rc" -eq 0 ] || { log "needs-fix candidate list invalid; refusing ready work"; return 2; }
  [ ! -s "$selection_file" ] && return 1
  [ "$(wc -l < "$selection_file")" -eq 1 ] || { log "needs-fix candidate selection ambiguous; refusing ready work"; return 2; }
  IFS=$'\t' read -r pr candidate_sha < "$selection_file" || { log "needs-fix candidate selection invalid; refusing ready work"; return 2; }
  [ "$pr" -gt 0 ] 2>/dev/null || { log "needs-fix record missing or ambiguous for PR $pr"; return 2; }
  [[ -z "$candidate_sha" || "$candidate_sha" =~ ^[0-9a-f]{40}$ ]] || { log "needs-fix candidate SHA invalid; refusing ready work"; return 2; }
  [ -n "$candidate_sha" ] || { printf 'needs-fix record missing for PR %s\n' "$pr" > "$STATE/needs-fix-refusal-$pr.txt"; log "needs-fix record missing for PR #$pr; refusing ready work"; return 2; }
  meta=$RUNS/needs-fix-$pr-meta.json
  if ! gh pr view "$pr" -R "$REPO" --json number,state,headRefOid,headRefName,baseRefName,headRepositoryOwner,headRepository,closingIssuesReferences,labels > "$meta" 2>"$STATE/needs-fix-query.err"; then
    log "needs-fix PR #$pr metadata query failed; refusing ready work"; return 2
  fi
  record=$dir/$pr-$candidate_sha.json
  [ -f "$record" ] && [ ! -L "$record" ] || { printf 'needs-fix record missing for PR %s\n' "$pr" > "$STATE/needs-fix-refusal-$pr.txt"; log "needs-fix record missing for PR #$pr; refusing ready work"; return 2; }
  if ! python3 -I -B - "$ENGINE/sup/engine/tooling_pilot.py" "$meta" "$record" "$STATE/issues" "$REPO" "$pr" > "$RUNS/needs-fix-$pr-check.txt" 2>&1 <<'PY'
import hashlib, importlib.util, json, pathlib, sys
module_path, meta_path, record_path, snapshots, repo, pr = sys.argv[1:]
spec = importlib.util.spec_from_file_location('tooling_pilot', module_path)
pilot = importlib.util.module_from_spec(spec); spec.loader.exec_module(pilot)
pr = int(pr)
meta = json.loads(pathlib.Path(meta_path).read_text(encoding='utf-8'))
labels = [x.get('name') for x in meta.get('labels', []) if isinstance(x, dict)]
issues = meta.get('closingIssuesReferences', [])
if len(issues) != 1 or type(issues[0].get('number')) is not int:
    raise SystemExit('needs-fix PR must close exactly one issue')
issue = issues[0]['number']
sha = meta.get('headRefOid')
expected = {'pr': pr, 'sha': sha, 'issue': issue, 'repository': repo}
owner = meta.get('headRepositoryOwner')
owner = owner.get('login') if isinstance(owner, dict) else None
head_repo = meta.get('headRepository')
head_repo = head_repo.get('nameWithOwner') if isinstance(head_repo, dict) else None
pilot.validate_needs_fix_pr({'pr': meta.get('number'), 'state': meta.get('state'), 'sha': sha,
    'branch': meta.get('headRefName'), 'base': meta.get('baseRefName'), 'issue': issue,
    'head_owner': owner, 'head_repository': head_repo, 'repository': repo}, expected)
if 'pilot:needs-fix' not in labels:
    raise SystemExit('needs-fix label missing on PR')
raw = pathlib.Path(record_path).read_bytes()
record = pilot.parse_needs_fix_record(raw, expected)
snapshot = pathlib.Path(snapshots) / (str(issue) + '.md')
if snapshot.is_symlink() or not snapshot.is_file():
    raise SystemExit('immutable issue snapshot missing')
data = snapshot.read_bytes()
snapshot_text = snapshot.read_text(encoding='utf-8')
pilot.allowed_paths(snapshot_text)
pilot.validate_snapshot_digest(record, data)
print(f'{issue}\n{sha}\n{record["rendered"]}')
PY
  then
    cause=$(python3 -I -B "$ENGINE/sup/engine/failure_tail.py" "$RUNS/needs-fix-$pr-check.txt")
    printf '%s\n' "needs-fix intake refused: $cause" > "$STATE/needs-fix-refusal-$pr.txt"
    if grep -q 'immutable issue snapshot missing' "$RUNS/needs-fix-$pr-check.txt"; then
      printf 'missing immutable issue snapshot for PR %s at %s\n' "$pr" "$(date -u +%FT%TZ)" > "$STATE/ESCALATE-$pr"
    fi
    log "needs-fix intake refused for PR #$pr; refusing ready work"
    return 2
  fi
  issue=$(sed -n '1p' "$RUNS/needs-fix-$pr-check.txt")
  sha=$(sed -n '2p' "$RUNS/needs-fix-$pr-check.txt")
  REPAIR_PR=$pr REPAIR_SHA=$sha REPAIR_ISSUE=$issue
  REPAIR_BRANCH=$(python3 -I -B - "$meta" <<'PY'
import json, pathlib, sys
print(json.loads(pathlib.Path(sys.argv[1]).read_text())['headRefName'])
PY
  ) || return 2
  if [ -e "$STATE/fixrounds-$pr.jsonl" ] && { [ -L "$STATE/fixrounds-$pr.jsonl" ] || [ ! -f "$STATE/fixrounds-$pr.jsonl" ]; }; then
    log "needs-fix intake event write failed for PR #$pr; refusing ready work"; return 2
  fi
  status=$(python3 -I -B - "$ENGINE/sup/engine/tooling_pilot.py" "$STATE/fixrounds-$pr.jsonl" "$STATE/fixcount-$pr" <<'PY'
import importlib.util, pathlib, sys
spec=importlib.util.spec_from_file_location('tp',sys.argv[1]); tp=importlib.util.module_from_spec(spec); spec.loader.exec_module(tp)
events,count=map(pathlib.Path,sys.argv[2:])
rounds=tp.parse_fix_rounds(events.read_bytes() if events.exists() else b'')
number=tp.parse_fix_count(count.read_bytes() if count.exists() else b'')
print(1 if number or rounds else 0)
PY
  ) || { printf 'malformed needs-fix round state for PR %s\n' "$pr" > "$STATE/needs-fix-refusal-$pr.txt"; log "needs-fix round state malformed for PR #$pr; refusing ready work"; return 2; }
  if [ "$status" = 1 ] || [ -e "$STATE/ESCALATE-$pr" ]; then
    python3 -I -B - "$STATE/ESCALATE-$pr" "$pr" "$sha" <<'PY'
import os, pathlib, sys
target = pathlib.Path(sys.argv[1]); temporary = target.with_name(target.name + '.new')
fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w', encoding='utf-8') as out:
    out.write(f'needs-fix intake refused: one-round cap or escalation for PR {sys.argv[2]} at {sys.argv[3]}\n')
    out.flush(); os.fsync(out.fileno())
os.replace(temporary, target)
PY
    [ "$?" -eq 0 ] || { log "needs-fix escalation write failed for PR #$pr; refusing ready work"; return 2; }
    log "needs-fix PR #$pr reached one-round cap; escalated"
    return 2
  fi
  python3 -I -B - "$ENGINE/sup/engine/tooling_pilot.py" "$STATE/fixrounds-$pr.jsonl" "$record" "$pr" "$issue" "$sha" <<'PY'
import importlib.util, pathlib, sys
module_path, path, record_path, pr, issue, sha = sys.argv[1:]
spec = importlib.util.spec_from_file_location('tooling_pilot', module_path)
pilot = importlib.util.module_from_spec(spec); spec.loader.exec_module(pilot)
try:
    pilot.append_intake_event(path, int(pr), int(issue), sha,
                              pathlib.Path(record_path).read_bytes())
except OSError as exc:
    print('needs-fix intake event write failed: ' + str(exc), file=sys.stderr)
    raise SystemExit(1)
PY
  [ "$?" -eq 0 ] || { log "needs-fix intake event write failed for PR #$pr; refusing ready work"; return 2; }
  log "needs-fix intake accepted (PR #$pr)"
  return 0
}

repair_refuse() {
  local code=$1 message=$2
  printf 'needs-fix repair refused for PR #%s: %s\n' "${REPAIR_PR:-unknown}" "$message" > "$STATE/needs-fix-repair-refusal-${REPAIR_PR:-unknown}.txt"
  log "needs-fix repair refused for PR #${REPAIR_PR:-unknown}: $message"
  exit "$code"
}

repair_identity_check() {
  local meta=$1
  gh pr view "$REPAIR_PR" -R "$REPO" --json number,state,headRefOid,headRefName,baseRefName,headRepositoryOwner,headRepository,closingIssuesReferences,labels > "$meta" 2>"$STATE/needs-fix-query.err" || return 1
  python3 -I -B - "$ENGINE/sup/engine/tooling_pilot.py" "$meta" "$REPO" "$REPAIR_PR" "$REPAIR_ISSUE" "$REPAIR_SHA" "$REPAIR_BRANCH" <<'PY'
import importlib.util, json, pathlib, sys
spec = importlib.util.spec_from_file_location('tp', sys.argv[1]); tp = importlib.util.module_from_spec(spec); spec.loader.exec_module(tp)
m = json.loads(pathlib.Path(sys.argv[2]).read_text()); owner=m.get('headRepositoryOwner') or {}; repo=m.get('headRepository') or {}; refs=m.get('closingIssuesReferences') or []
labels=[x.get('name') for x in m.get('labels', []) if isinstance(x,dict)]
tp.validate_needs_fix_pr({'pr':m.get('number'),'state':m.get('state'),'sha':m.get('headRefOid'),'branch':m.get('headRefName'),'base':m.get('baseRefName'),'issue':refs[0].get('number') if len(refs)==1 else None,'head_owner':owner.get('login'),'head_repository':repo.get('nameWithOwner'),'repository':sys.argv[3]}, {'pr':int(sys.argv[4]),'issue':int(sys.argv[5]),'sha':sys.argv[6],'repository':sys.argv[3]})
if 'pilot:needs-fix' not in labels: raise SystemExit('needs-fix label missing')
if m.get('headRefName') != sys.argv[7]: raise SystemExit('needs-fix branch changed')
PY
}

repair_record_attempt() {
  local events=$STATE/fixrounds-$REPAIR_PR.jsonl count=$STATE/fixcount-$REPAIR_PR
  python3 -I -B - "$ENGINE/sup/engine/tooling_pilot.py" "$events" "$count" "$REPAIR_PR" "$REPAIR_ISSUE" "$REPAIR_SHA" <<'PY'
import importlib.util, json, os, pathlib, sys, tempfile
spec=importlib.util.spec_from_file_location('tp',sys.argv[1]); tp=importlib.util.module_from_spec(spec); spec.loader.exec_module(tp)
events=pathlib.Path(sys.argv[2]); count=pathlib.Path(sys.argv[3]); pr,issue,head=map(str,sys.argv[4:])
raw=events.read_bytes() if events.exists() else b''
used=tp.parse_fix_rounds(raw)
try: old=tp.parse_fix_count(count.read_bytes() if count.exists() else b'')
except (ValueError, OSError): raise SystemExit('invalid fixcount')
if old not in (0,1) or used >= 1: raise SystemExit('one-round cap reached')
row=tp.repair_event('attempt',int(pr),int(issue),head)
with events.open('ab') as out: out.write(json.dumps(row,separators=(',',':')).encode()+b'\n'); out.flush(); os.fsync(out.fileno())
tmp=count.with_name(count.name+'.new')
fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
with os.fdopen(fd,'w') as out: out.write('1\n'); out.flush(); os.fsync(out.fileno())
os.replace(tmp,count)
d=os.open(count.parent,os.O_RDONLY); os.fsync(d); os.close(d)
PY
}
