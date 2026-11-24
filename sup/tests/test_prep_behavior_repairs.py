"""F16/F18/F19 production-shell boundaries, without live effects."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import code_generation
from sup.checks.verify_prep_extraction import verify,reconstruct
ROOT=Path(__file__).resolve().parents[2]


class PrepBehavior(unittest.TestCase):
    def test_central_commands_never_use_materialized_worker_root(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            contents={'baloot-autopilot3/sup/prep/'+n:(ROOT/'sup/prep'/n).read_bytes() for n in ('claims.sh','runtime.sh')}
            gen=code_generation.materialize(root,contents,'a'*40)
            claims=(gen/'baloot-autopilot3/sup/prep/claims.sh').read_text()
            script='''D="$GEN/baloot-autopilot3"; BALOOT_HOST=sknana; KW_S=/central/baloot-state
KW_SSH=printf; CLAIM_GENERATION=abc; CLAIM_TOKEN=abc
'''+claims+'''\nlifecycle ask-continue 7
lifecycle signature 7 sig
claim_fence 7
release_pr 7
'''
            r=subprocess.run(['bash','-c',script],env=dict(os.environ,GEN=str(gen)),capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr);self.assertNotIn(str(gen),r.stdout)
            for name in ('owner_continuation.py','pr_lifecycle.py','claim.sh'):
                self.assertIn('/central/sup/'+name,r.stdout)
        # Other central helpers and publication custody use central state-root paths too.
        for name in ('packet-reservation.sh','owner-grants.sh','packet-admission.sh'):
            lines=[l for l in (ROOT/'sup/prep'/name).read_text().splitlines() if '$KW_SSH' in l]
            self.assertTrue(lines);self.assertTrue(all("'$D/sup/" not in l for l in lines))
        self.assertIn("str(Path(a.state).parent/'sup/lease-publish.py')",(ROOT/'sup/lease-publish.py').read_text())

    def test_narrative_escalation_preserves_sealed_evidence_and_mirrors_notes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);state=root/'state';central=root/'central';state.mkdir();central.mkdir()
            for d in (state,central):
                (d/'evidence-7.md').write_text('sealed primary')
                (d/'evidence-7.md.identity.json').write_text('sealed identity')
            source=(ROOT/'sup/prep/repair-existing.sh').read_text()
            start=source.index('  if printf');end=source.index('\n  cp ',start) if '\n  cp ' in source[start:] else source.index('\n  { cat "$S/evidence-',start)
            block=source[start:end]
            mirror=(ROOT/'sup/prep/mirror-escalation.sh').read_text()
            script='''S="$STATE"; KW_S="$CENTRAL"; BALOOT_HOST=sknana; KW_SSH=ssh_fixture; fixpr=7; R=fixture
_trl="FAIL commit-trailers: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa: missing"
gh(){ :; }; wake_sup(){ :; }; log(){ :; }; ssh_fixture(){ bash -c "$1"; }
'''+mirror+'\n'+block
            result=subprocess.run(['bash','-c',script],env=dict(os.environ,STATE=str(state),CENTRAL=str(central)),capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            for d in (state,central):
                self.assertEqual((d/'evidence-7.md').read_text(),'sealed primary')
                self.assertEqual((d/'evidence-7.md.identity.json').read_text(),'sealed identity')
                self.assertIn('published commits',(d/'repair-notes-7.md').read_text())
            self.assertIn('repair-notes-7.md',(central/'ESCALATE-7').read_text())

    def test_remedy_releases_roadmap_lock_and_uses_private_chooser_report(self):
        for selected in ('TASK-1','NO_TASK','CLEAN-TASK'):
            with self.subTest(selected=selected),tempfile.TemporaryDirectory() as td:
                root=Path(td);(root/'state').mkdir();(root/'repo/.autopilot').mkdir(parents=True)
                (root/'plan-next-action.json').write_text('stale private report')
                script='''D="$ROOT"; S="$ROOT/state"; W="$ROOT"; R=fixture; SLOT=1; QUEUE_SLOT=1; DED=""; DED_PRIO=""; cap=0; A1_CAP=4
cd "$W/repo"; log(){ :; }; gh(){ :; }; nice(){ shift 2; "$@"; }
python3(){
 case "$1" in
 */plan-next.py)
   if [ "$SELECTED" != CLEAN-TASK ]; then printf '%s' chooser-original > "$S/plan-next-action.json"; fi
   if [ "$SELECTED" = NO_TASK ]; then echo NO_TASK; return 1; fi
   echo "$SELECTED" > .autopilot/chosen-item.txt; echo packet > .autopilot/task-packet.md; echo "$SELECTED";;
 */plan_remedy.py)
   (exec 8> "$D/.prep-roadmap.lock"; flock -n 8) || { echo lock-held > "$W/failure"; return 1; }
   echo later-chooser > "$S/plan-next-action.json"
   if [ "$SELECTED" = CLEAN-TASK ]; then [ ! -e "$3" ] || { echo stale-report > "$W/failure"; return 1; }; echo done > "$W/remedy"; return 0; fi
   [ "$(cat "$3")" = chooser-original ] || { echo mixed-report > "$W/failure"; return 1; }
   [ "$SELECTED" = NO_TASK ] || test -s "$S/claims/slot1" || { echo missing-claim > "$W/failure"; return 1; }
   echo done > "$W/remedy";;
 esac
}
'''+(ROOT/'sup/prep/select-task.sh').read_text()
                result=subprocess.run(['bash','-c',script],env=dict(os.environ,ROOT=str(root),SELECTED=selected),capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertFalse((root/'failure').exists(),(root/'failure').read_text() if (root/'failure').exists() else '')
                self.assertEqual((root/'remedy').read_text().strip(),'done')

    def test_old_notes_cannot_contaminate_fresh_primary_head(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'.autopilot').mkdir();(root/'state').mkdir()
            primary='GATE IDENTITY head='+'a'*40+'\nfailed current assertion\n'
            (root/'state/evidence-7.md').write_text(primary)
            (root/'state/repair-notes-7.md').write_text('GATE IDENTITY head='+'b'*40+'\nold diagnostic')
            source=(ROOT/'sup/prep/repair-existing.sh').read_text()
            start=source.index('  cp "$S/evidence-$fixpr.md" .autopilot/fix-evidence.md')
            end=source.index('  # Central attempt receipts consume exact delivered content;',start)
            result=subprocess.run(['bash','-c','S="$PWD/state"; fixpr=7\n'+source[start:end]],cwd=root,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual((root/'.autopilot/fix-evidence.md').read_text(),primary)
            self.assertIn('b'*40,(root/'.autopilot/repair-notes.md').read_text())
            import nochange_preflight
            # The exact freshness consumer receives the untouched primary file.
            output=subprocess.run([sys.executable,str(ROOT/'sup/nochange_preflight.py'),'stale',str(root/'.autopilot/fix-evidence.md'),'--head','a'*40],capture_output=True,text=True)
            self.assertNotEqual(output.returncode,0)

    def test_control_writers_do_not_redirect_to_primary_evidence(self):
        import re
        for name in ('repair-existing.sh','repair-exit.sh','repair-rounds.sh','review.sh',
                     'publication.sh','author-selfcheck.sh','library-admission.sh'):
            source=(ROOT/'sup/prep'/name).read_text()
            self.assertIsNone(re.search(r'>+\s*"\$S/evidence-[^" ]+"',source),name)
        self.assertNotIn('cat > /home/khalid/work/baloot-autopilot3/baloot-state/evidence-',
                         (ROOT/'sup/prep/select-work.sh').read_text())

    def test_behavior_certificate_keeps_original_reconstruction_honest(self):
        result=verify(ROOT);self.assertEqual(result['declare_f'],'HISTORICAL_PASS')
        self.assertGreater(result['behavior_revisions'],0)
        original=json.loads((ROOT/'sup/prep/history/s1-extraction.json').read_text())
        import hashlib
        self.assertEqual(hashlib.sha256(reconstruct(ROOT)).hexdigest(),original['parent_sha256'])


if __name__=='__main__':unittest.main()
