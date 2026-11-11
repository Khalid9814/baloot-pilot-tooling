"""Fresh-Claude adapter's fixed flags and publication rules; no model calls."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch,Mock
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import isolation_claude as adapter

class ClaudeTransportTests(unittest.TestCase):
    def run_adapter(self,events,code=0):
        process=Mock();process.stdout=[(json.dumps(e)+'\n').encode() for e in events];process.wait.return_value=code
        stdin=Mock();stdin.buffer=io.BytesIO(b'only shared inputs')
        out=io.StringIO()
        with patch.object(sys,'argv',['isolation_claude.py','opus']),patch.object(sys,'stdin',stdin),patch.object(adapter.subprocess,'Popen',return_value=process) as popen,patch.object(adapter,'Path') as path,contextlib.redirect_stdout(out):
            rc=adapter.main();return rc,popen.call_args.args[0],path,out.getvalue()
    def test_fresh_fixed_flags_and_successful_answer(self):
        rc,cmd,path,out=self.run_adapter([dict(type='user',message=dict(content=[dict(type='tool_result',is_error=False)])),dict(type='result',subtype='success',is_error=False,result='fresh answer')])
        self.assertEqual(rc,0);self.assertIn('--no-session-persistence',cmd);self.assertIn('--strict-mcp-config',cmd)
        self.assertEqual(cmd[cmd.index('--setting-sources')+1],'');self.assertNotIn('--resume',cmd);self.assertNotIn('--continue',cmd)
        self.assertIn('--disable-slash-commands',cmd);self.assertIn('--tools',cmd)
        self.assertEqual(cmd[cmd.index('--tools')+1],'Bash,Read,Glob,Grep')
        path.assert_called_once_with('/run/result/answer');path.return_value.write_text.assert_called_once_with('fresh answer')
        self.assertEqual(json.loads(out)['item']['exit_code'],0)
    def test_failed_tool_is_recorded(self):
        rc,cmd,path,out=self.run_adapter([dict(type='user',message=dict(content=[dict(type='tool_result',is_error=True)])),dict(type='result',subtype='success',result='answer')])
        self.assertEqual(json.loads(out)['item']['exit_code'],1)
    def test_mcp_pairs_capture_success_empty_error_and_ignore_unmatched(self):
        import isolate
        for content,error,expected in [([dict(type='text',text='private docs')],False,True),([],False,False),(['failure'],True,False)]:
            events=[]
            for tool in ('resolve-library-id','query-docs'):
                events += [dict(type='assistant',message=dict(content=[dict(type='tool_use',id=tool,name='mcp__context7__'+tool)])),
                           dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id=tool,content=content,is_error=error)]))]
            events += [dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id='unmatched',content=['not MCP evidence'])])),
                       dict(type='result',subtype='success',result='answer')]
            rc,cmd,path,out=self.run_adapter(events)
            c=isolate.CommandEvidence();c.feed(out.encode());rows=c.finish()['mcp_tools']
            self.assertEqual(len(rows),2)
            self.assertEqual({r['tool'] for r in rows},{'resolve-library-id','query-docs'})
            self.assertEqual(all(r['result_present'] and not r['error_present'] for r in rows),expected)
            self.assertNotIn('private docs',out)

    def test_private_claude_home_and_cache_are_declared(self):
        from isolation_policy import sandbox,visible
        from sup.tests.test_isolation import fixture_config
        cfg=fixture_config(Path('/fixture'));cfg['position_agent']='Claude';cfg['position_model']='sonnet'
        argv=sandbox(cfg,'/socket','/transport/result',[])
        for key,value in [('HOME',cfg['codex_home']),('XDG_CACHE_HOME',cfg['codex_home']+'/cache')]:
            self.assertTrue(any(argv[i:i+3]==['--setenv',key,value] for i in range(len(argv))))
            self.assertTrue(visible(value+'/claude-cli-nodejs/log.jsonl',cfg))

    def test_error_result_never_publishes(self):
        rc,cmd,path,out=self.run_adapter([dict(type='result',subtype='error_during_execution',is_error=True,result='partial')])
        self.assertEqual(rc,1);path.assert_not_called();self.assertEqual(json.loads(out)['type'],'turn.failed')
    def test_nonzero_runtime_never_publishes(self):
        rc,cmd,path,out=self.run_adapter([dict(type='result',subtype='success',result='partial')],code=7)
        self.assertEqual(rc,7);path.assert_not_called()

if __name__=='__main__':unittest.main()
