"""Private actual notification code with explicit fake provider responses."""
import json
from pathlib import Path
import shutil

SUP=Path(__file__).resolve().parents[1]


def install_helpers(pilot):
    pilot=Path(pilot);(pilot/'sup').mkdir(exist_ok=True)
    shutil.copytree(SUP/'watchdog_parts',pilot/'sup/watchdog_parts',dirs_exist_ok=True)
    for name in ('pr_lifecycle.py','landed_entry.py'):
        shutil.copy2(SUP/name,pilot/'sup'/name)


def configure_channels(pilot,log,fail=None):
    """No test-only production switch: actual adapters call fake local binaries."""
    pilot=Path(pilot);install_helpers(pilot);binary=pilot/'bin';binary.mkdir(exist_ok=True)
    state=pilot/'baloot-state';state.mkdir(exist_ok=True)
    (state/'supervisor-session').write_text('fixture-session\n')
    config=pilot/'telegram.env';config.write_text('TELEGRAM_BOT_TOKEN=fixture\nTELEGRAM_CHAT_ID=-100\n')
    source=(SUP.parent/'baloot.sh').read_text();start=source.index('tg() {');end=source.index('\n}',start)+2
    (pilot/'baloot.sh').write_text(source[start:end].replace('/home/khalid/.config/baloot-autopilot/telegram.env',str(config))+'\n')
    curl=binary/'curl'
    curl.write_text('''#!/usr/bin/env python3
import json,sys
from pathlib import Path
args=sys.argv[1:];text=next(a[5:] for a in args if a.startswith('text='))
with Path('''+repr(str(log))+''').open('a') as out:out.write('notify\\n')
failed='''+repr(str(fail) if fail else '')+'''
if failed and Path(failed).exists():
 print(json.dumps(dict(ok=False,error_code=429,description='Too Many Requests',parameters=dict(retry_after=1))));print('429',end='')
else:
 print(json.dumps(dict(ok=True,result=dict(message_id=10,text=text,chat=dict(id=-100)))));print('200',end='')
''');curl.chmod(0o755)
    wake=(SUP/'wake-supervisor.sh').read_text().replace('/home/khalid/.npm-global/bin',str(binary))
    (pilot/'sup/wake-supervisor.sh').write_text(wake)
    client=binary/'claude';client.write_text('#!/bin/bash\necho wake >> '+__import__('shlex').quote(str(log))+'\nexit 0\n');client.chmod(0o755)


def make_retry_due(pilot):
    """Advance only the private integration fixture's proven-rejection clock."""
    root=Path(pilot)/'baloot-state/watchdog/delivery/events'
    for path in root.glob('*/telegram.json'):
        row=json.loads(path.read_text())
        if row.get('status')=='rejected':
            row['retry_at']=0;path.write_text(json.dumps(row))
            terminal=path.parent/row['attempt']/'terminal.json';proof=json.loads(terminal.read_text())
            proof['retry_at']=0;terminal.write_text(json.dumps(proof))


def late_wake_success(pilot):
    """Simulate the existing actual notifier's delayed exact-attempt receipt."""
    import time
    root=Path(pilot)/'baloot-state/watchdog/delivery/events'
    for path in root.glob('*/wake.json'):
        row=json.loads(path.read_text());directory=path.parent/row['attempt'];directory.mkdir(exist_ok=True)
        (directory/'terminal.json').write_text(json.dumps(dict(attempt=row['attempt'],key='crit-'+row['event'],
            message_sha256=row['message_sha256'],status='success',completed_at=time.time())))
