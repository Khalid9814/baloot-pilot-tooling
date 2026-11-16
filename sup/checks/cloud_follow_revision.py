"""Closed A5-15 policy revision; original S8 assertion inventory stays sealed."""
import hashlib
import ast
import json
from pathlib import Path

NAME = 'test_enforce_fix3.py'
ORIGINAL = 'e5526897294f3e9f5d88fd7af130802c4b4cc1cf58af474f0b85262d12d878db'
FOLLOW_INVENTORY = '4c58d1290c268471586009bb20de12d2d43b65561f837b7f01e629a32f901a08'
REPLACEMENTS = (
    (b'        # Run the real publication-failure branch: only explicit staged bypasses it.\n',
     b'        # A bare marker cannot authorize bypass of failed record publication.\n'),
    (b"                self.assertEqual('REACHED_CHECK_WAIT' in result.stdout,mode in (None,'staged'),result.stderr)\n",
     b"                self.assertFalse('REACHED_CHECK_WAIT' in result.stdout,result.stderr)\n"
     b'                self.assertNotEqual(result.returncode,0,result.stderr)\n'),
)


def historical_test(root, name, current):
    """Accept exactly the two documented byte substitutions, never a new seal."""
    if name != NAME:
        return current
    old = (Path(root)/'sup/cloud_review/history/test_enforce_fix3.before').read_bytes()
    if hashlib.sha256(old).hexdigest() != ORIGINAL:
        raise ValueError('original S8 test bytes differ')
    revised = old
    for before, after in REPLACEMENTS:
        if revised.count(before) != 1:
            raise ValueError('A5-15 test revision is not unique')
        revised = revised.replace(before, after)
    if current != revised:
        raise ValueError('current S8 test exceeds explicit A5-15 refusal revision')
    return old


def verify(root):
    """Static source proof; neither imports nor executes tests or applications."""
    root = Path(root)
    raw = (root/'sup/cloud_review/follow-tests.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != FOLLOW_INVENTORY:
        raise ValueError('original S8 inventory was resealed')
    expected = json.loads(raw)
    for name, inventory in expected.items():
        data = historical_test(root,name,(root/'sup/tests'/name).read_bytes())
        tree = ast.parse(data)
        tests = sorted(node.name for node in ast.walk(tree)
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name.startswith('test_'))
        assertions = [ast.dump(node,include_attributes=False) for node in ast.walk(tree)
            if isinstance(node,ast.Assert) or (isinstance(node,ast.Call) and
                isinstance(node.func,ast.Attribute) and node.func.attr.startswith('assert'))]
        actual = dict(tests=tests,assertions_sha256=hashlib.sha256('\n'.join(assertions).encode()).hexdigest())
        if actual != inventory:
            raise ValueError('original S8 assertion inventory differs: '+name)
    return len(expected)
