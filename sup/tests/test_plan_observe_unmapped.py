"""Lesson 334: a merged PR with no plan-slice identity must not stop observe forever."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plan_observe  # noqa: E402

PLAN = dict(base='aaa', slices=[dict(slice_id='OWNER-INDEX-DOC')])
MERGED = [dict(number=1723, merge_commit_sha='m1')]


def unknown(n):
    raise ValueError('missing/ambiguous task identity for #' + str(n))


def run(frozen):
    state = Path(tempfile.mkdtemp())
    started = {'LR130-REAUDIT'} if frozen else set()
    v = plan_observe.observe(PLAN, state, 'bbb', MERGED, started, lambda s: False,
                             lambda old, new: ['m1'], unknown)
    return v, (state / 'plan-observed-main').read_text().strip()


def test_unmapped_merge_outside_freeze_is_recorded():
    v, marker = run(False)
    assert v == [] and marker == 'bbb'


def test_unmapped_merge_during_freeze_fails_closed():
    v, marker = run(True)
    assert v and 'out-of-slot merge #1723' in v[0] and marker == 'bbb'


if __name__ == '__main__':
    test_unmapped_merge_outside_freeze_is_recorded()
    test_unmapped_merge_during_freeze_fails_closed()
    print('ok')
