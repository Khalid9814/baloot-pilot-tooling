# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json,subprocess,sys
def load(ref):
    d=json.loads(subprocess.check_output(['git','show',ref+':contracts/state_machine_test_bindings.json']))
    out=set()
    def walk(o,path=()):
        if isinstance(o,dict):
            if o.get('status')=='proven' or o.get('proven') is True:
                out.add(json.dumps({k:v for k,v in o.items() if k in('machine','from','to','transition','id','event')},sort_keys=True)+str(path[:2]))
            for k,v in o.items(): walk(v,path+(k,))
        elif isinstance(o,list):
            for v in o: walk(v,path)
    walk(d); return out
m=load('origin/main')
for p in sys.argv[1:]:
    r=load('refs/sup/pr'+p); print(p,'main',len(m),'pr',len(r),'lost',len(m-r))
