"""Replay isolation surface policy from sealed host metadata observations."""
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
from isolation_policy import surface

def verified_surface(provider,config):
    class ObservedPath:
        def __init__(self,path):self.path=Path(path)
        def __str__(self):return str(self.path)
        def __truediv__(self,other):return ObservedPath(self.path/other)
        @property
        def name(self):return self.path.name
        @property
        def parent(self):return ObservedPath(self.path.parent)
        @property
        def name(self):return self.path.name
        @property
        def parents(self):return self.path.parents
        def fact(self,operation):
            key='isolation-surface:'+str(self.path)+':'+operation
            if hasattr(provider,'surface_fact'):return provider.surface_fact(key)
            value=getattr(self.path,operation)(**({'strict':True} if operation=='resolve' else {}))
            if isinstance(value,Path):value=str(value)
            provider.inputs[key]=json.dumps(value).encode();return value
        def is_file(self):return self.fact('is_file')
        def is_dir(self):return self.fact('is_dir')
        def is_symlink(self):return self.fact('is_symlink')
        def exists(self):return self.fact('exists')
        def read_text(self):return self.fact('read_text')
        def resolve(self,strict=False):return ObservedPath(self.fact('resolve'))
    return surface(config,path_factory=ObservedPath)
