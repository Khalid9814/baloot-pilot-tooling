"""G103 SDK inventory through the actual shell producer (no tool startup).
CI: sup/enforcement-selftest.sh discovery.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1]


class SdkInventory(unittest.TestCase):
    def test_G103_symlink_sdk_keeps_selected_path_and_resolves_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);bins=root/'bin';bins.mkdir();home=root/'home';home.mkdir()
            sdk=root/'custom-sdk';(sdk/'bin/cache').mkdir(parents=True)
            launcher=sdk/'bin/flutter';launcher.write_text('#!/bin/sh\necho should-not-start >&2\nexit 99\n');launcher.chmod(0o755)
            record=sdk/'bin/cache/flutter.version.json';record.write_text(json.dumps(dict(frameworkVersion='3.35.4',channel='stable')))
            selected=bins/'flutter';selected.symlink_to(launcher)
            for t in ('strace','socat','bwrap','node','codex','gh'):
                p=bins/t;p.write_text('#!/bin/sh\necho fixture\n');p.chmod(0o755)
            (bins/'python3').symlink_to(sys.executable)
            (root/'host_prerequisites.py').write_bytes((SUP/'host_prerequisites.py').read_bytes())
            script=root/'host-deps.sh';script.write_text((SUP/'host-deps.sh').read_text().replace('/opt/flutter',str(root/'absent')))
            env=dict(os.environ,HOME=str(home),BALOOT_BIN_DIR=str(bins));env.pop('FLUTTER_ROOT',None)
            def run():
                r=subprocess.run(['bash',str(script)],env=env,capture_output=True,text=True,timeout=10)
                self.assertEqual(r.returncode,0,r.stderr);self.assertNotIn('should-not-start',r.stdout+r.stderr)
                return r.stdout
            out=run();self.assertIn('flutter present\n',out)
            self.assertIn('# flutter path='+str(selected)+' version=Flutter 3.35.4',out)
            record.write_text('broken json');self.assertIn('flutter missing\n',run())
            record.write_text(json.dumps(dict(frameworkVersion='3.35.4')));self.assertIn('flutter present\n',run())
            launcher.unlink();self.assertIn('flutter missing\n',run())


if __name__=='__main__':unittest.main()
