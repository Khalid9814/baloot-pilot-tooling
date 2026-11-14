publish_followups() ( # Proposal publication and registry acknowledgement are recoverable.
  local stage nf tid key dest tmp digest history
  stage=$(mktemp -d "$C/.followups.XXXXXX") || return 1
  trap 'rm -rf "$stage"' EXIT
  # Parse Markdown sections independently, then stage by their thread identity.
  printf '%s\n' "$body" > "$stage/body.md" || return 1
  python3 - "$stage" "$n" <<'FOLLOWUPS' || return 1
import re,sys
from pathlib import Path
from markdown_it import MarkdownIt
root=Path(sys.argv[1]);lines=(root/'body.md').read_text().splitlines(keepends=True)
tokens=MarkdownIt().parse(''.join(lines));sections=[];seen=set()
headings=[(t.map[0],tokens[i+1].content) for i,t in enumerate(tokens) if t.type=='heading_open' and t.tag=='h2']
for i,(start,title) in enumerate(headings):
    if not title.startswith('FOLLOWUP '):continue
    end=headings[i+1][0] if i+1<len(headings) else len(lines)
    block=''.join(lines[start+1:end]);ids=[line for line in block.splitlines() if line.startswith('THREAD-ID:')]
    if len(ids)!=1 or not re.fullmatch(r'THREAD-ID: PRRT_[A-Za-z0-9_-]+',ids[0]):
        raise ValueError('FOLLOWUP requires one unambiguous THREAD-ID')
    tid=ids[0].removeprefix('THREAD-ID: ')
    if tid in seen:raise ValueError('duplicate FOLLOWUP thread identity')
    seen.add(tid);sections.append((tid,title,block))
for tid,title,block in sections:
    (root/(tid+'.md')).write_text('# FOLLOWUP PROPOSAL from cloud review of PR #'+sys.argv[2]+': '+title+'\nGATE-MERGED: '+sys.argv[2]+'\n'+block)
FOLLOWUPS
  rm -f "$stage/body.md"
  for nf in "$stage"/*.md; do
    [ -e "$nf" ] || continue
    tid=${nf##*/}; tid=${tid%.md}
    key=$tid
    mkdir -p "$S/followup-proposals" || return 1
    exec 6> "$S/.followup-registry.lock"; flock -w 5 6 || return 1
    dest="$S/followup-proposals/$key.md"
    # Never trust the registry alone: a legacy/incomplete registration is repaired.
    # Thread identity is the key; changed wording supersedes the proposal while
    # preserving both versions as content-addressed history for supervisor admission.
    history="$S/followup-proposals/history/$key"
    mkdir -p "$history" || return 1
    if [ -e "$dest" ]; then
      digest=$(sha256sum "$dest" | cut -d' ' -f1)
      cp -n "$dest" "$history/$digest.md" || return 1
    fi
    digest=$(sha256sum "$nf" | cut -d' ' -f1)
    cp -n "$nf" "$history/$digest.md" || return 1
    tmp=$(mktemp "$S/followup-proposals/.proposal.XXXXXX") || return 1
    cp "$nf" "$tmp" && mv -fT "$tmp" "$dest" || { rm -f "$tmp"; return 1; }
    tmp=$(mktemp "$S/.followup-registry.XXXXXX") || return 1
    { [ ! -e "$S/followup-registry.tsv" ] || awk -F '\t' -v key="$key" '$1 != key' "$S/followup-registry.tsv"; } > "$tmp" &&
      printf '%s\t%s\t%s\t%s\n' "$key" "$n" "$dest" "$(date -u +%FT%TZ)" >> "$tmp" &&
      mv -f "$tmp" "$S/followup-registry.tsv" || { rm -f "$tmp"; return 1; }
    exec 6>&-
  done
)
