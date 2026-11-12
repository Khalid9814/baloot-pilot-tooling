"""Shared legacy incident continuation, verified through the echoed owner chain."""
import os,re
from pathlib import Path

def verify_incidents(state,pr):
    state=Path(state);pr=str(pr)
    stops = [p for p in state.glob('ESCALATE-'+pr+'*')
             if p.name in ('ESCALATE-'+pr,) or p.name.startswith(('ESCALATE-'+pr+'.', 'ESCALATE-'+pr+'-'))]
    stops = [p for p in stops if p.is_file() and re.search(r'\bnochange-owner\b',p.read_text())]
    counters = []
    for name in ('nochange-count-', 'nochange-real-'):
        path = state/(name+pr)
        if path.is_file():
            value = path.read_text().strip()
            if not re.fullmatch(r'[0-9]+', value):raise ValueError('no-change boundary unreadable; no credit')
            if int(value) >= 2:counters.append(path)
    if not stops and not counters:return None
    try:
        if not stops or any(p.name == 'ESCALATE-'+pr for p in stops):
            raise ValueError('active or unidentified no-change stop')
        marker = state/('owner-continue-'+pr)
        rounds = marker.read_text().strip()
        if not re.fullmatch(r'[1-9][0-9]*', rounds):raise ValueError('continuation round missing')
        from plan_owner import Owner, CHAIN, PAIR, AFFIRM
        from plan_records import sha, utc
        ledger = Path(os.environ.get('BALOOT_OWNER_LEDGER',os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md')))
        chain = Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
        owner = Owner({}, ledger.read_text, chain.read_text)
        blocks = owner.blocks()
        continued = []
        for stop in stops:
            digest = sha(stop.read_bytes()); sid = 'CONTINUE-'+pr+'-'+digest
            prefix = f'Continue #{pr} after nochange-owner incident sha256={digest} at round '
            candidates = []
            for span, block in blocks:
                pair = PAIR.fullmatch(block)
                if not pair:continue
                match = re.fullmatch(re.escape(prefix)+r'([1-9][0-9]*)\?',pair[2])
                if not match or int(match[1]) > int(rounds):continue
                stamp = CHAIN.OWNER.match(block)[1]
                if utc(stamp) <= stop.stat().st_mtime or marker.stat().st_mtime <= stop.stat().st_mtime:continue
                candidates.append((int(span.split('-')[0]),stamp,span,block,pair[2]))
            if not candidates:raise ValueError('no chained continuation for incident '+digest)
            # Inspect the latest applicable candidate, not an earlier affirmative
            # that Owner.answer correctly refuses as superseded by its renewal.
            _,stamp,span,block,question = max(candidates)
            verifier = Owner(dict(slices=[dict(slice_id=sid,question_en=question)]),ledger.read_text,chain.read_text)
            answer = verifier.answer(sid,dict(evidence_url='ledger:'+stamp+'#L'+span.split('-')[0],evidence_sha256=sha(block.encode())))
            if answer['answer'] not in AFFIRM:raise ValueError('continuation is not affirmative')
            continued.append(utc(stamp))
        if counters and max(p.stat().st_mtime for p in counters) >= max(continued):
            raise ValueError('new no-change boundary after continuation')
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError('owner no-change stop unresolved; no credit: '+str(error))
    return sha(('\n'.join(str(x) for x in continued)+'|'+rounds).encode())
