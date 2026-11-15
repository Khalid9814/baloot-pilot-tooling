"""Execute the production shell functions and effective summary consumers."""
import json
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests.test_audit8_b4_gate import source_gate

ROOT=Path(__file__).resolve().parents[2]


def function(path,name):
    text=(ROOT/path).read_text();start=text.index(name+'() {')
    end=text.index('\n}',start)+2
    return text[start:end]


class Shell(unittest.TestCase):
    def run_shell(self,code,root,**env):
        return subprocess.run(['bash','-c',code],cwd=root,capture_output=True,text=True,
                              env=dict(os.environ,**env),timeout=20)

    def test_G073_git_discovery_error_is_not_an_empty_selection(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'scripts').mkdir();(root/'scripts/pin.test.mjs').touch()
            for failing in ('diff','ls-files','grep'):
                code=source_gate()+f'''
git() {{
 if [ "$1" = {failing} ]; then return 2; fi
 case "$1" in diff) echo scripts/shared.mjs ;; grep) echo scripts/pin.test.mjs ;; esac
}}
gate_pinned_tests base
'''
                r=self.run_shell(code,root)
                self.assertNotEqual(r.returncode,0,failing+' '+r.stdout+r.stderr)
            # grep rc=1 is the documented legitimate no-match status.
            r=self.run_shell(source_gate()+'''
git(){ case "$1" in diff) echo scripts/shared.mjs ;; grep) return 1 ;; esac; }
gate_pinned_tests base
''',root)
            self.assertEqual((r.returncode,r.stdout),(0,''),r.stderr)

    def test_G073_light_caller_propagates_mapper_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            code=source_gate()+f'''
W={root}; D={ROOT}; S={root}; pr=7
gate_light_authorized() {{ return 0; }}
gate_fast_checks() {{ return 0; }}
log() {{ :; }}
gate_pinned_tests() {{ return 2; }}
git() {{ echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; }}
local_gate
'''
            r=self.run_shell(code,root)
            self.assertNotEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn('pinned test discovery', (root/'gate.log').read_text())

    def test_G078_each_whitespace_failure_has_its_own_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for failed in ('git diff --check base HEAD','git diff --check','git diff --cached --check'):
                code=source_gate()+f'''
D={ROOT}; W={root}; S={root}
python3() {{ return 0; }}
git() {{ if [ "git $*" = "$FAILED_COMMAND" ]; then echo 'file.ts:1: trailing whitespace'; return 1; fi; }}
gate_fast_checks base {root}/gate.log
rc=$?
gate_summary {root}/gate.log > {root}/summary
exit "$rc"
'''
                (root/'gate.log').write_text('')
                r=self.run_shell(code,root,FAILED_COMMAND=failed)
                self.assertNotEqual(r.returncode,0,r.stderr)
                summary=(root/'summary').read_text()
                self.assertIn('## FAIL: '+failed,summary)
                self.assertNotIn('## FAIL: commit-trailers',summary)

    def test_G075_heavy_size_failure_reaches_actual_split_consumer(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'state').mkdir()
            # Extract and execute the actual heavy command runner and size call.
            source=(ROOT/'gate.sh').read_text()
            start=source.index('  gate_run() {');end=source.index('\n  # Baloot port:',start)
            size=next(l for l in source.splitlines() if 'gate_run ' in l and '/pr-size.py ' in l)
            from sup.tests.gate_checkpoint_fixture import checkpoint_setup,checkpoint_receipt
            setup=checkpoint_setup(root)
            code=source_gate()+setup+f'''
gate_tools={ROOT}/companion/devtools; base=base; rc=0
'''+source[start:end]+'''
timeout(){ return 1; }
'''+size+f'''
gate_failed 7
[ -s {root}/state/ESCALATE-7 ]
'''
            r=self.run_shell(code,root,CASE=str(root),PILOT=str(ROOT))
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn('### FAILED: pr-size',(root/'gate.log').read_text())
            self.assertIn('split-checkpoint',(root/'state/ESCALATE-7').read_text())
            row,checkpoint=checkpoint_receipt(root)
            self.assertEqual(checkpoint['source']['kind'],'size')
            self.assertTrue(row['stopped'])
            self.assertEqual(row['rounds']['attempts'],[])
            commands=[json.loads(line) for line in (root/'gate-commands.jsonl').read_text().splitlines()]
            self.assertEqual([(item['command'],item['exit_code']) for item in commands],[('pr-size',1)])
            census=root/'gate.log.commands.jsonl';seal=json.loads((root/'gate.log.commands.seal.json').read_bytes())
            self.assertEqual(seal['log_sha256'],hashlib.sha256((root/'gate.log').read_bytes()).hexdigest())
            self.assertEqual(seal['census_sha256'],hashlib.sha256(census.read_bytes()).hexdigest())
            self.assertEqual(json.loads(census.read_text())['exit_code'],1)

    def test_G112_shared_sender_requires_http_and_api_acknowledgement(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);config=root/'telegram.env'
            config.write_text('TELEGRAM_BOT_TOKEN=fixture\nTELEGRAM_CHAT_ID=-100\n')
            sender=function('baloot.sh','tg').replace('/home/khalid/.config/baloot-autopilot/telegram.env',str(config))
            for payload,rc,http,ok in (('{"ok":true}',0,200,True),('{"ok":false,"error_code":401}',0,200,False),
                                  ('{"ok":true}',22,500,False),('{"ok":true}',0,302,False),
                                  ('bad json',0,200,False),('{"ok":"true"}',0,200,False)):
                code=sender+'''
curl(){ printf '%s\\n%s' "$PAYLOAD" "$HTTP"; return "$CURL_RC"; }
tg hello
'''
                r=self.run_shell(code,root,BALOOT_NOTIFY='1',PAYLOAD=payload,CURL_RC=str(rc),HTTP=str(http))
                self.assertEqual(r.returncode==0,ok,payload+r.stderr)
            # Execute the actual watchdog channel, which imports this sender.
            pilot=root/'pilot';pilot.mkdir();(pilot/'baloot.sh').write_text(sender+'\n')
            from sup.tests.notification_fixture import install_helpers
            install_helpers(pilot)
            wrapper=root/'watchdog.sh'
            wrapper.write_text((ROOT/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(pilot)))
            binary=root/'bin';binary.mkdir();curl=binary/'curl'
            curl.write_text("#!/bin/bash\nprintf '%s\\n200' \"$PAYLOAD\"\n");curl.chmod(0o755)
            pending=root/'pending';pending.write_text('CRITICAL fixture alert\n')
            full=json.dumps(dict(ok=True,result=dict(message_id=1,text='Baloot: CRITICAL fixture alert',chat=dict(id=-100))))
            for payload,expected in (('{"ok":false}',1),(full,0)):
                # Independent API scenarios have independent journals: an
                # unresolved first scenario must never become resend authority.
                casepilot=pilot/str(expected);casepilot.mkdir()
                (casepilot/'baloot.sh').write_text(sender+'\n');install_helpers(casepilot)
                wrapper.write_text((ROOT/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(casepilot)))
                pending.write_text('CRITICAL fixture alert\n')
                r=self.run_shell(f'bash {wrapper} --telegram {pending}',root,BALOOT_NOTIFY='1',
                                 PAYLOAD=payload,PATH=str(binary)+':'+os.environ['PATH'])
                self.assertEqual(r.returncode,expected,r.stderr)
                self.assertEqual(pending.read_text(),'CRITICAL fixture alert\n')
