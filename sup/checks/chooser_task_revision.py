"""Exact Issue21 chooser behavior delta over the unchanged extraction proof.

The Task state, complete acquired-row identity and lock receipt publication are
behavior changes. Reverse only these literal edits for historical reconstruction;
never replace the original certificate or accept a caller-supplied body digest.
"""
import hashlib

CERTIFICATE = 'sup/plan_next_parts/extraction.json'
CERTIFICATE_SHA256 = 'a8f13ab6bbc2383b0f0acabcb03087cf2ae0d6635e146a7cd5c05bacc73fc0f6'

EDITS = {'real_env': [["    env.locks = Locks(TASKS/'locks', env.now, env.open_prs, pr_state, live)\n",
               "    env.locks = Locks(TASKS/'locks', env.now, env.open_prs, pr_state, "
               'live,state=env.state)\n']],
 'write_handoff': [["    bodies = [('plan-admission.json', receipt), *evidence_bodies, ('task-packet.md', "
                    "data), ('chosen-item.txt', f'{sid}\\n{title}\\n'.encode('utf-8'))]\n",
                    '    from task_close.admission import captured\n'
                    '    lock_receipt=captured(env,admitted,data)\n'
                    "    bodies = [('plan-locks.json',json.dumps(lock_receipt).encode()), "
                    "('plan-admission.json', receipt), *evidence_bodies, ('task-packet.md', data), "
                    "('chosen-item.txt', f'{sid}\\n{title}\\n'.encode('utf-8'))]\n"]],
 'release_attempt': [['    from plan_locks import utc\n    with env.locks.transaction():\n',
                      '    with env.locks.transaction():\n'],
                     ["            if row.get('slice_id') == sid and row.get('acquired') == utc(acquired) "
                      "and row.get('pr') is None:\n",
                      "            if row==getattr(env,'acquired_rows',{}).get(str(path)) and row.get('pr') "
                      'is None:\n']],
 'publish_admission': [["    names = ('task-packet.md', 'chosen-item.txt', 'plan-admission.json',\n",
                        "    names = ('task-packet.md', 'chosen-item.txt', "
                        "'plan-admission.json','plan-locks.json',\n"],
                       ['',
                        '    from task_close import admission as task_admission\n'
                        '    '
                        "lock_receipt=task_admission.captured(env,admitted,Path(admitted['packet']).read_bytes())\n"
                        '    lock_path=task_admission.path(env.state,lock_receipt)\n'
                        '    previous_locks=lock_path.read_bytes() if lock_path.exists() else None\n'],
                       ['', '                task_admission.install(env.state,lock_receipt)\n'],
                       ['',
                        '                if previous_locks is None:lock_path.unlink(missing_ok=True)\n'
                        '                else:atomic(lock_path,previous_locks)\n']],
 'evaluate': [['',
               '                    env.acquired_rows={str(path):json.loads(path.read_bytes()) for path in '
               'paths}\n']]}


def verify_certificate(raw):
    if hashlib.sha256(raw).hexdigest() != CERTIFICATE_SHA256:
        raise ValueError('original chooser certificate was resealed')


def historical_body(name, current):
    for before, after in reversed(EDITS.get(name, ())):
        before, after = before.encode(), after.encode()
        if not after or current.count(after) != 1:
            raise ValueError('chooser Task revision is not unique: ' + name)
        current = current.replace(after, before, 1)
    return current
