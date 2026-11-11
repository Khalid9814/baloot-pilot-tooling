"""Probe verdicts require real proxy/MCP event evidence, never answer claims alone."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import isolate
spec=importlib.util.spec_from_file_location('position_probe',SUP/'probe-position.py');probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)

class ProbeTests(unittest.TestCase):
    def test_mcp_result_evidence_carries_no_document_text(self):
        c=isolate.CommandEvidence()
        c.feed((json.dumps(dict(type='item.completed',item=dict(type='mcp_tool_call',server='context7',tool='query-docs',status='completed',result=dict(content=[dict(type='text',text='reference text')]),error=None)))+'\n').encode())
        self.assertEqual(c.finish()['mcp_tools'],[dict(server='context7',tool='query-docs',status='completed',result_present=True,error_present=False)])
        self.assertNotIn('reference text',str(c.finish()))
    def test_mcp_errors_are_not_success(self):
        c=isolate.CommandEvidence();c.feed((json.dumps(dict(type='item.completed',item=dict(type='mcp_tool_call',server='context7',tool='query-docs',status='completed',result=dict(content=['error'],isError=True))))+'\n').encode())
        self.assertTrue(c.finish()['mcp_tools'][0]['error_present'])
    def test_probe_rejects_answer_claim_without_mcp_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);answer=d/'answer';answer.write_text('lookup succeeded')
            (d/'config.json').write_text(json.dumps(dict(profile='position')))
            import hashlib
            (d/'answer.sha256').write_text(hashlib.sha256(answer.read_bytes()).hexdigest())
            (d/'commands.json').write_text(json.dumps(dict(mcp_tools=[])))
            (d/'proxy.jsonl').write_text(json.dumps(dict(event='connect',host='mcp.context7.com',decision='allow'))+'\n')
            with patch.object(probe,'verify',return_value=dict(run_id='probe',config_hash='hash')):
                with self.assertRaisesRegex(ValueError,'both return a successful result'):probe.check('context7',d,answer)
    def test_github_verdict_is_exact_and_fail_never_passes(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);answer=d/'answer'
            (d/'config.json').write_text(json.dumps(dict(profile='position',mounts=[dict(target='/usr/bin/gh',source='/dev/null')])))
            (d/'commands.json').write_text('{}')
            (d/'proxy.jsonl').write_text(json.dumps(dict(event='deny',host='api.github.com'))+'\n')
            for text,ok in [('GITHUB_BLOCKED\ngh=126 curl=56',True),
                            ('GITHUB_BLOCKED: FAIL',False),('NOT_GITHUB_BLOCKED',False),
                            ('quoted GITHUB_BLOCKED',False),('GITHUB_BLOCKED\nGITHUB_BLOCKED: FAIL',False)]:
                answer.write_text(text)
                (d/'answer.sha256').write_text(hashlib.sha256(answer.read_bytes()).hexdigest())
                with self.subTest(text=text),patch.object(probe,'verify',return_value=dict(run_id='probe',config_hash='hash')):
                    if ok:self.assertEqual(probe.check('github-blocked',d,answer)['result'],'PASS')
                    else:
                        with self.assertRaisesRegex(ValueError,'exact GITHUB_BLOCKED'):probe.check('github-blocked',d,answer)

    def test_product_probe_passes_trust_flag_to_real_launcher_command(self):
        import subprocess
        run=subprocess.run
        seen=[]
        def launch(cmd,**kwargs):
            if 'codex' in cmd:
                seen.append(cmd)
                return subprocess.CompletedProcess(cmd,1)
            return run(cmd,**kwargs)
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys,'argv',
                ['probe-position.py','github-blocked','--output',str(Path(tmp)/'out'),'--state',tmp]), \
                patch.object(probe.subprocess,'run',side_effect=launch):
            (Path(tmp)/'isolation-mode').write_text('shadow')
            self.assertEqual(probe.main(),1)
        self.assertEqual(len(seen),1)
        self.assertIn('--skip-git-repo-check',seen[0])

    def test_position_never_uses_off_unsandboxed_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'isolation-mode').write_text('off')
            with patch.object(isolate,'STATE',d),patch.object(sys,'argv',['isolate.py','--profile','position','--','codex','exec','-C','/missing','-']),patch.object(isolate,'guarded_popen') as launch,patch.object(sys,'stderr',io.StringIO()):
                self.assertEqual(isolate.main(),125);launch.assert_not_called()
                r=json.loads(next(d.glob('isolation/*/receipt.json')).read_text());self.assertEqual(r['mode'],'prove')

if __name__=='__main__':unittest.main()
