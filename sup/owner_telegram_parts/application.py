"""Bridge: application methods; dependencies resolve through the public entry."""


class ApplicationMethods:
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
                fields.update(grant=args[4], epoch=int(args[5]), handled=args[6])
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
            # Pending custody comes first: even a crash before the outbox save
            # leaves proof that this operation has not attempted a label edit.
            journal = dict(expected, phase='prepared')
            save_release(self.state, pr, journal)
            q.update(application='releasing', handled=str(handled),
                     release_attempts=q.get('release_attempts', 0)+1)
            self.save(data)
            self.audit('release-attempt', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                       generation=generation, attempt=q['release_attempts'])
        # The original escalation remains open. Only unhold's final locks can
        # cross the mutation boundary and mark the operation verified.
        previous_generation = getattr(self.operation, 'release_generation', None)
        self.operation.release_generation = q['release_generation']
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
        with self._owner_api.locked(self.state/'.claimlock.mutex'):
            journal = release_record(self.state, pr)
            if not journal or any(journal.get(k) != v for k, v in expected.items()):
                raise self._owner_api.Refused('release operation changed after unhold')
            if journal['phase'] != 'completed':
                # Exit 0 is the unhold contract: final locked label readback succeeded.
                journal['phase'] = 'verified'; save_release(self.state, pr, journal)
                finish_release_locked(self.state, pr, journal)
        q['application'] = 'applied'; self.save(data)
        self.audit(operation+'-applied', pr=pr, line=q['receipt']['line'])
