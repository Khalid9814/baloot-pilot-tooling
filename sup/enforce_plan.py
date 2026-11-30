"""Installation lifecycle only; never installs or authorizes a plan."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
from pathlib import Path
import sys
from repair_lifecycle.records import read


def load(path,state):
    path=Path(path);root=Path(state);root.mkdir(parents=True,exist_ok=True)
    marker=root/'enforcement-plan-installed';alert=root/'enforcement-plan-alert.json'
    try:
        if path.is_symlink():raise ValueError('plan is symlinked')
        if not path.exists():
            reason=('LOST_INSTALLED_PLAN: merge refused' if marker.exists() else
                    'UNINSTALLED_PLAN: plan admission, freeze and ruleset execution unavailable; independent merge gates remain enforced')
            alert.write_text(json.dumps(dict(severity='CRIT' if marker.exists() else 'WARN',reason=reason))+'\n')
            print(reason+': '+str(path),file=sys.stderr)
            if marker.exists():raise ValueError(reason)
            return None
        raw = read(path, 4194304)
        if raw is None:
            raise FileNotFoundError(path)
        obj = json.loads(raw.decode('utf-8'))
        if not isinstance(obj,dict) or not isinstance(obj.get('slices'),list) or not isinstance(obj.get('execution_policy'),dict):
            raise ValueError('invalid installed plan')
        marker.write_text(str(path.resolve())+'\n')
        alert.unlink(missing_ok=True)
        return obj
    except (OSError, ValueError, RecursionError) as e:
        alert.write_text(json.dumps(dict(severity='CRIT',reason='plan unavailable: '+str(e)))+'\n')
        print('plan unavailable; merge refused: '+str(e),file=sys.stderr)
        raise
