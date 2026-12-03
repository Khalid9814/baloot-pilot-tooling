"""Bridge application methods; dependencies resolve through the public entry.

LIBRARY_ADMISSION: key parsing | re@3.12 | re.fullmatch | Py3.12 re docs 2026-11-24 | application.py
LIBRARY_ADMISSION: process | subprocess@3.12 | run(argv, timeout) | Py3.12 subprocess docs 2026-11-24 | application.py
LIBRARY_ADMISSION: lock | fcntl@3.12 | flock, monotonic, sleep | Py3.12 fcntl/time docs 2026-11-24 | application.py
LIBRARY_ADMISSION: atomic | decision_inventory@repo | run_mutation | decision_inventory.py 2026-11-24 | application.py
LIBRARY_ADMISSION: request JSON | owner_requests@current | Requests.load | owner_requests.py 2026-11-24 | application.py
LIBRARY_ADMISSION: paths | pathlib@3.12 | Path.resolve/mkdir/write_text | pathlib docs 2026-11-24 | application.py
"""


class ApplicationMethods:
    def release_operation_id(self, q, pr, operation, binding, handled):
        identity = dict(binding, operation=operation, handled=handled,
                        pr=pr, repo=self._owner_api.REPO,
                        update_id=q['pending']['update_id'])
        return self._owner_api.hashlib.sha256(
            self._owner_api.json.dumps(identity, sort_keys=True).encode()).hexdigest()

    def apply_github_approval(self, data, q, fields):
        import fcntl
        import re
        import subprocess
        import time
        import decision_inventory
        import owner_requests
        import merge_enforcement

        refused = self._owner_api.Refused
        pending = q.get('pending')
        if not isinstance(pending, dict) or pending.get('answer') != 'اعتمد':
            raise refused('GitHub approval requires the exact affirmative button')
        key = q.get('key')
        key_match = re.fullmatch(
            r'GITHUB-APPROVAL pr=#([1-9][0-9]*) head=([0-9a-f]{40}) diff=([0-9a-f]{64})',
            key or '',
        )
        if (not key_match or int(key_match[1]) != fields['pr'] or
            key_match[2][:12] != fields['head_prefix'] or key_match[3][:12] != fields['diff_prefix']):
            raise refused('invalid GitHub approval key')
        receipt = q.get('receipt')
        reference = receipt.get('reference') if isinstance(receipt, dict) else None
        ref_match = re.fullmatch(r'ledger:(20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z)#L([1-9][0-9]*)', reference or '')
        if not ref_match:
            raise refused('invalid GitHub approval receipt reference')
        if self._owner_api.os.environ.get('REBASED_FROM'):
            raise refused(
                'REBASED_FROM carry-forward is disabled (lesson 216); '
                'a fresh owner chat approval is required'
            )
        repository = getattr(self, 'github_repository', self._owner_api.Path('/home/khalid/work/baloot-platform'))
        merge_lock = (self.state.parent/'.baloot.lock').open('a')
        deadline = time.monotonic()+600
        while True:
            try:
                fcntl.flock(merge_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    merge_lock.close()
                    raise refused('merge slot busy; approval was not recorded')
                time.sleep(0.1)
        request_api = self._owner_api
        try:
            requests = owner_requests.Requests(self.state, time.time())
            with requests.transaction():
                try:
                    request_data = requests.load()
                except ValueError as error:
                    raise refused('invalid GitHub approval key') from error
                active = request_data.get('active')
                if not isinstance(active, dict):
                    raise refused('invalid GitHub approval key')
                delivery = active.get('delivery') if isinstance(active, dict) else None
                ask = delivery.get('ask') if isinstance(delivery, dict) else None
                ask_receipt = ask.get('receipt') if isinstance(ask, dict) else None
                attempt = ask.get('attempt') if isinstance(ask, dict) else None
                question = q.get('question')
                question_sha256 = (
                    request_api.hashlib.sha256(question.encode()).hexdigest()
                    if isinstance(question, str) else None
                )
                if (not active or not isinstance(delivery, dict) or not isinstance(ask, dict) or
                    type(attempt) is not int or attempt < 1 or
                    active.get('kind') != 'GITHUB-APPROVAL' or
                    active.get('pr') != fields['pr'] or active.get('attempt') != attempt or
                    delivery.get('key') != key or q.get('key') != key or
                    delivery.get('ask_question') != question or
                    q.get('id') != request_api.hashlib.sha256(key.encode()).hexdigest() or
                    q.get('question_sha256') != question_sha256 or
                    type(q.get('message_id')) is not int or q['message_id'] <= 0 or
                    ask.get('status') not in ('inflight', 'sent')):
                    raise refused('invalid GitHub approval key')
                if ask.get('status') == 'inflight':
                    raise self._owner_api.ConsumptionPending('owner ask delivery receipt pending')
                if (not isinstance(ask_receipt, dict) or
                    ask_receipt.get('question_id') != q.get('id') or
                    ask_receipt.get('message_id') != q.get('message_id') or
                    ask_receipt.get('question_sha256') != q.get('question_sha256')):
                    raise refused('invalid GitHub approval key')

                def run(args):
                    return subprocess.run(
                        args, cwd=repository, capture_output=True, timeout=60, check=False
                    )

                runtime_root = self._owner_api.Path(
                    self._owner_api.os.environ.get('BALOOT_LOCK_ROOT', self.state.parent)
                )
                git_dir = runtime_root/'github-approval-git'
                if git_dir.is_symlink():
                    raise refused('GitHub approval fetch failed')
                git_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                source_objects = run(['git', 'rev-parse', '--git-path', 'objects'])
                remote = run(['git', 'remote', 'get-url', 'origin'])
                if source_objects.returncode or remote.returncode:
                    raise refused('GitHub approval fetch failed')
                source_objects_path = (
                    self._owner_api.Path(repository)/source_objects.stdout.decode().strip()
                )
                if not source_objects_path.is_absolute():
                    source_objects_path = self._owner_api.Path(repository)/source_objects_path
                source_objects_path = source_objects_path.resolve()
                alternates = git_dir/'objects'/'info'/'alternates'
                alternates.parent.mkdir(parents=True, exist_ok=True)
                alternates.write_text(str(source_objects_path)+'\n')
                initialized = run(['git', '--git-dir='+str(git_dir), 'rev-parse', '--git-dir'])
                if initialized.returncode:
                    result = run(['git', 'init', '--bare', '--quiet', str(git_dir)])
                    if result.returncode:
                        raise refused('GitHub approval fetch failed')
                    alternates.write_text(str(source_objects_path)+'\n')
                config = run([
                    'git', '--git-dir='+str(git_dir), 'config', 'remote.origin.url',
                    remote.stdout.decode().strip(),
                ])
                if config.returncode:
                    raise refused('GitHub approval fetch failed')

                def run_git(args):
                    return run(['git', '--git-dir='+str(git_dir), *args])

                view = run([
                    'gh', 'pr', 'view', str(fields['pr']), '--json', 'headRefOid',
                    '-q', '.headRefOid',
                ])
                if view.returncode:
                    raise refused('GitHub approval current-head check failed')
                head = view.stdout.decode().strip()
                if not re.fullmatch('[0-9a-f]{40}', head) or head[:12] != fields['head_prefix']:
                    raise refused('GitHub approval head changed')
                pull_ref = f"refs/owner-approval/pr-{fields['pr']}/head"
                for args in (['fetch', 'origin', '+refs/heads/main:refs/remotes/origin/main'],
                             ['fetch', 'origin',
                              f'+refs/pull/{fields["pr"]}/head:{pull_ref}']):
                    result = run_git(args)
                    if result.returncode:
                        raise refused('GitHub approval fetch failed')
                fetched = run_git(['rev-parse', pull_ref])
                if fetched.returncode or fetched.stdout.decode().strip() != head:
                    raise refused('fetched head differs')
                ancestor = run_git([
                    'merge-base', '--is-ancestor', 'refs/remotes/origin/main', pull_ref,
                ])
                if ancestor.returncode:
                    raise refused(
                        'head is behind origin/main: sync the PR with main first, then ask '
                        'the owner on the new head; refusing'
                    )
                try:
                    diff = merge_enforcement.run([
                        'git', '--git-dir='+str(git_dir), 'diff', '--no-ext-diff',
                        '--no-textconv', '--full-index',
                        f'refs/remotes/origin/main...{pull_ref}', '--', '.github',
                    ])
                except (OSError, ValueError, subprocess.SubprocessError):
                    raise refused('GitHub approval diff check failed')
                digest = request_api.hashlib.sha256(diff.encode()).hexdigest()
                if (digest[:12] != fields['diff_prefix'] or active.get('head') != head or
                    active.get('diff') != digest or key_match[2] != head or key_match[3] != digest):
                    raise refused('GitHub approval active reservation changed')
                env = dict(request_api.os.environ, LEDGER=str(self.ledger),
                           OWNER_CHAIN=str(self.chain), OWNER_CHAIN_PLAN=str(self.plan),
                           OWNER_CHAIN_CHECKPOINT=str(self.checkpoint_path()))
                checker = subprocess.run(['bash', str(request_api.SUP/'ledger-approval-check.sh'),
                                          str(fields['pr']), head, digest, ref_match[1]],
                                         env=env, capture_output=True, timeout=60, check=False)
                if checker.returncode:
                    raise refused('ledger approval check failed; refusing')
                marker = self.state/f'owner-approved-github-{fields["pr"]}'
                script = ('import os\nimport shutil\nimport sys\nimport tempfile\n'
                          'from datetime import datetime, timezone\nfrom pathlib import Path\n'
                          'p = Path(sys.argv[1])\nvalue = sys.argv[2].encode()\n'
                          'backup = p.with_name(p.name + ".prev-" + datetime.now(timezone.utc).strftime("%m%d%H%M"))\n'
                          'if p.exists():\n    shutil.copy2(p, backup)\n'
                          'fd, name = tempfile.mkstemp(dir=p.parent)\n'
                          'os.write(fd, value)\nos.fsync(fd)\nos.close(fd)\nos.replace(name, p)')
                with request_api.locked(self.state/'.claimlock.mutex'):
                    status = decision_inventory.run_mutation(
                        self.state, [request_api.sys.executable, '-c', script, str(marker),
                                     f'{digest} ledger:{ref_match[1]} {head}'], locked=True)
                if status:
                    raise refused('GitHub approval marker publication failed')
        finally:
            fcntl.flock(merge_lock, fcntl.LOCK_UN)
            merge_lock.close()
        q['application'] = 'github-approved'
        self.save(data)
        self.audit('github-approval-applied', pr=fields['pr'], line=receipt.get('line'))

    def command(self, args, **kwargs):
        env = dict(self._owner_api.os.environ, OWNER_CHAIN_PLAN=str(self.plan),
                   OWNER_CHAIN_CHECKPOINT=str(self.checkpoint_path()))
        result = self._owner_api.subprocess.run(args, env=env, capture_output=True, text=True, **kwargs)
        unhold = args[:2] == ['bash', str(self._owner_api.SUP/'unhold.sh')]
        if unhold:
            # This fixed local script reads release state, never Telegram config
            # or credentials. Keep its diagnostic, including an empty stderr.
            fields = dict(pr=int(args[2]), exit_code=result.returncode, stderr=result.stderr)
            if len(args) >= 8:
                fields.update(grant=args[4], epoch=args[5], handled=args[6])
            operation_id = getattr(self.operation, 'audit_operation_id', None)
            if operation_id is not None:
                phase = {0: 'unhold', 3: 'deferred'}.get(result.returncode, 'refused')
                fields.update(operation_id=operation_id, phase=phase)
            self.audit('unhold-result', **fields)
        if result.returncode:
            if unhold:
                reason = f'unhold.sh exit_code={result.returncode}; stderr={result.stderr or "<empty>"}'
                if result.returncode == 3: raise self._owner_api.ReleaseDeferred(reason)
                raise self._owner_api.Refused(reason)
            raise self._owner_api.Refused(result.stderr.strip() or f'command failed rc={result.returncode}')
        return result.stdout

    def checkpoint_path(self):
        from plan_owner import CHAIN
        return CHAIN.checkpoint_path(self.chain)

    def echo_checkpoint(self, data, q):
        from plan_owner import CHAIN
        text = self.chain.read_text()
        plan = self._owner_api.json.loads(self.plan.read_text()) if self.plan.exists() else CHAIN.seed_plan(text)
        head = CHAIN.verify(text, CHAIN.inventory(self.ledger.read_text(), plan))
        count = len(CHAIN.decode(text))
        echo = q.get('echo')
        if not echo or echo['head'] != head:
            message = f"سطر السجل {q['receipt']['line']}\nعدد الكتل {count}\nبصمة السلسلة {head}"
            response = self.call('sendMessage', dict(chat_id=q['chat_id'], text=message))
            if (type(response.get('message_id')) is not int or response['message_id'] <= 0 or
                response.get('chat', {}).get('id') != q['chat_id'] or response.get('text') != message):
                raise self._owner_api.Refused('unexpected checkpoint echo identity/bytes')
            q['echo'] = dict(head=head, blocks=count, message_id=response['message_id'])
            self.save(data)  # a completed send can retry the checkpoint without resending
        self.command([self._owner_api.sys.executable, str(self._owner_api.SUP/'owner-ledger-chain.py'), 'checkpoint',
                      '--ledger', str(self.ledger), '--chain', str(self.chain), '--plan', str(self.plan),
                      '--checkpoint', str(self.checkpoint_path()), '--expected-head', head,
                      '--echo-reference', f"telegram message_id={q['echo']['message_id']}"], timeout=30)
        q['checkpoint_recorded'] = True; self.save(data)
        self.audit('checkpoint-recorded', line=q['receipt']['line'], head=head,
                   message_id=q['echo']['message_id'])

    def verify_scope(self, pr):
        # Execute the SAME Python used by prep.sh owner_grant. Never source the
        # live shell script (it starts work), and never maintain a second verifier.
        source = (self._owner_api.SUP.parent/'prep.sh').read_text()
        start = "<<'PYGRANT'\n"; end = '\nPYGRANT\n'
        if source.count(start) != 1 or source.count(end) != 1:
            raise self._owner_api.Refused('owner_grant Python boundary missing or ambiguous')
        code = source.split(start, 1)[1].split(end, 1)[0]
        self.command([self._owner_api.sys.executable, '-', str(self._owner_api.SUP), str(self.state), self._owner_api.REPO, 'scope', str(pr), '', '',
                      str(self.ledger), str(self.chain), '', '', '', ''], input=code, timeout=30)

    def unhold(self, pr, binding=None):
        release_state = self._owner_api.RELEASE_STATE
        if (self.state.is_symlink() or release_state.is_symlink() or
                self.state.resolve() != release_state.resolve()):
            raise self._owner_api.Refused(
                f'release is production-only: bridge state {self.state} is not the release target')
        args = ['bash', str(self._owner_api.SUP/'unhold.sh'), str(pr), 'needs-fix']
        if binding:
            args += [binding['grant'], str(binding['epoch']), binding['handled'], binding['escalation_sha256']]
            if binding.get('operation') == 'scope': args += ['scope']
            generation = getattr(self.operation, 'release_generation', None)
            if generation:
                if binding.get('operation') == 'scope': args += [generation]
                else: args.append(generation)
        self.command(args, timeout=240)

    def apply_scope(self, data, q, fields):
        pr = fields['pr']
        marker = self.state/f'owner-scope-{pr}'
        grant = dict(evidence_url=q['receipt']['reference'], operation='scope',
                     paths=fields['paths'], pr=pr, repo=self._owner_api.REPO)
        if marker.is_symlink(): raise self._owner_api.Refused('symlink scope grant')
        previous = marker.read_bytes() if marker.exists() else None
        self._owner_api.atomic(marker, self._owner_api.json.dumps(grant, sort_keys=True).encode())
        try: self.verify_scope(pr)
        except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError):
            if previous is None: marker.unlink(); self._owner_api.syncdir(self.state)
            else: self._owner_api.atomic(marker, previous)
            raise
        self.audit('scope-verified', pr=pr, line=q['receipt']['line'])
        identity = self._owner_api.hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        q['release_binding'] = dict(grant=identity, epoch='', operation='scope', paths=fields['paths'],
            escalation_sha256=q.get('scope_incident_sha256', ''))
        self.save(data)
        self.release(data, q, pr, 'scope')

    def release(self, data, q, pr, operation):
        from pr_lifecycle import (release_record, save_release, release_incident,
                                  finish_release_locked)
        handled = self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}"
        with self._owner_api.locked(self.state/'.claimlock.mutex'):
            if self.reconcile_release(data, q, pr): return
            binding = q.get('release_binding')
            if operation == 'continue':
                fresh = self.continue_release_binding(q, pr)
                if binding is not None and binding != fresh:
                    raise self._owner_api.Refused('deferred continuation epoch/grant/escalation changed')
                binding = fresh
                q['release_binding'] = binding
            if q.get('handled', str(handled)) != str(handled):
                raise self._owner_api.Refused('release handled destination changed')
            if handled.exists() or handled.is_symlink():
                raise self._owner_api.Refused('handled destination must be absent before release')
            if not binding or not release_incident(self.state, pr, dict(binding, operation=operation)):
                q.update(application='release-unrelated', completion_pending=False)
                self.save(data); return
            journal = release_record(self.state, pr)
            expected = dict(binding, operation=operation, handled=handled.name)
            if journal and any(journal.get(k) != v for k, v in expected.items()):
                # Completed older operations do not own a later incident.
                if journal.get('phase') not in ('completed', 'unrelated'): raise self._owner_api.Refused('another owner release is pending')
                journal = None
            if journal and journal['phase'] != 'prepared':
                raise self._owner_api.Refused('uncertain release requires read-only reconciliation')
            generation = self.release_generation()
            generations = q.setdefault('release_generations', [])
            previous = self.attempt_generation(q)
            if previous and previous not in generations: generations.append(previous)
            if q.get('release_attempts', 0) >= 3:
                if not self.renewable_release(q):
                    raise self._owner_api.ReleaseDeferred('owner release parked until its retry deadline')
                q.update(release_attempts=0)
            if generation not in generations: generations.append(generation)
            q['release_generation'] = generation
            expected['release_generation'] = generation
            operation_id = self.release_operation_id(q, pr, operation, binding, handled.name)
            # Pending custody comes first: even a crash before the outbox save
            # leaves proof that this operation has not attempted a label edit.
            journal = dict(expected, phase='prepared')
            save_release(self.state, pr, journal)
            q.update(application='releasing', handled=str(handled),
                     release_attempts=q.get('release_attempts', 0)+1)
            self.save(data)
            self.audit('release-attempt', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                       generation=generation, attempt=q['release_attempts'],
                       operation_id=operation_id, phase='attempt')
        # The original escalation remains open. Only unhold's final locks can
        # cross the mutation boundary and mark the operation verified.
        previous_generation = getattr(self.operation, 'release_generation', None)
        previous_operation_id = getattr(self.operation, 'audit_operation_id', None)
        self.operation.release_generation = q['release_generation']
        self.operation.audit_operation_id = operation_id
        try:
            self.unhold(pr, dict(binding, handled=handled.name))
        except self._owner_api.ReleaseDeferred:
            # This caller did not mutate. A concurrent bound caller may have
            # crossed that boundary; never downgrade its mutating custody.
            raise
        except Exception:
            # Includes timeouts before/after the POST: preserve custody and force
            # a label read before any future edit, even for older shell versions.
            with self._owner_api.locked(self.state/'.claimlock.mutex'):
                pending = release_record(self.state, pr)
                if (pending and pending['phase'] == 'prepared' and
                        all(pending.get(k) == v for k, v in expected.items())):
                    pending['phase'] = 'mutating'; save_release(self.state, pr, pending)
            raise
        finally:
            if previous_generation is None:
                try: del self.operation.release_generation
                except AttributeError: pass
            else:
                self.operation.release_generation = previous_generation
            if previous_operation_id is None:
                try: del self.operation.audit_operation_id
                except AttributeError: pass
            else:
                self.operation.audit_operation_id = previous_operation_id
        with self._owner_api.locked(self.state/'.claimlock.mutex'):
            journal = release_record(self.state, pr)
            if not journal or any(journal.get(k) != v for k, v in expected.items()):
                raise self._owner_api.Refused('release operation changed after unhold')
            if journal['phase'] != 'completed':
                # Exit 0 is the unhold contract: final locked label readback succeeded.
                journal['phase'] = 'verified'; save_release(self.state, pr, journal)
                finish_release_locked(self.state, pr, journal)
        q['application'] = 'applied'; self.save(data)
        self.audit(operation+'-applied', pr=pr, line=q['receipt']['line'],
                   operation_id=operation_id, phase='completion')
