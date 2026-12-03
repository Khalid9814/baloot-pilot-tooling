"""Bridge: recovery methods; dependencies resolve through the public entry."""

class RecoveryMethods:
    def consumption_pending(self, q):
        fields = self._owner_api.continue_grant(q['question'])
        if fields is None or not q.get('receipt'): return False
        path = self.state/f".owner-consume-{fields['pr']}.json"
        if path.is_symlink(): return False
        try: intent = self._owner_api.json.loads(path.read_bytes())
        except (OSError, ValueError): return False
        # Several settled answers for this PR remain in the outbox. Recovery
        # belongs only to the receipt named by the intent, never to all of them.
        return isinstance(intent, dict) and intent.get('identity') == self._owner_api.hashlib.sha256(q['receipt']['block'].encode()).hexdigest()

    def reconciliation_pending(self, q):
        if self.consumption_pending(q): return True
        if not q.get('release_binding'): return False
        fields = self._owner_api.continue_grant(q['question']) or self._owner_api.pr_scope(q['question'])
        if not fields: return False
        from pr_lifecycle import release_record
        journal = release_record(self.state, fields['pr'])
        # A crash may leave verified proof even if the row's last completion
        # flags no longer request work. Finish custody without another edit.
        if journal and journal['grant'] == q['release_binding']['grant'] and journal['phase'] == 'verified':
            return True
        return (q.get('application') in ('release-deferred', 'releasing', 'failed', 'release-unconfirmed')
                and (q.get('application') != 'release-unconfirmed' or
                     self._owner_api.time.time() >= q.get('release_reconcile_after', 0)))

    def retry_release(self, pr, grant):
        """Operator only: re-arm one approved operation after unchanged-label proof.

        Stop/quiesce the original unhold process first. This command never edits
        labels or records an owner answer. Polling resumes the existing decision
        through all normal incident, epoch, sync and final worker checks.
        """
        from plan_owner import Owner, PAIR
        from pr_lifecycle import release_record, release_incident, save_release, load
        with self._owner_api.locked(self.state.parent/'.prep-claim.lock'), self._owner_api.locked(self.state/'.claimlock.mutex'), \
                self._owner_api.locked(self.state/'.owner-telegram.lock'):
            journal = release_record(self.state, pr)
            if not journal or journal['phase'] != 'mutating' or journal.get('grant') != grant:
                raise self._owner_api.Refused('reset requires the exact mutating owner release')
            before = journal.get('labels_before')
            if (not isinstance(before, list) or not all(isinstance(v, str) for v in before) or
                    not {'autopilot:hold', 'autopilot:escalated'}.intersection(before)):
                raise self._owner_api.Refused('no held pre-edit label snapshot; manual investigation required')
            if not release_incident(self.state, pr, journal): raise self._owner_api.Refused('release incident changed')
            if journal['operation'] == 'continue':
                row = load(self.state, pr)
                if row['stopped'] or row['grant'] != grant or row['epoch'] != journal['epoch']:
                    raise self._owner_api.Refused('continuation epoch changed')
            data = self.load()
            candidates = (list(data['questions'].values())+list(data.get('continue_backfills', {}).values())+
                         list(data.get('scope_backfills', {}).values()))
            matches = [q for q in candidates if q.get('release_binding', {}).get('grant') == grant]
            if len(matches) != 1: raise self._owner_api.Refused('unique approved outbox operation required')
            q = matches[0]
            binding = dict(q['release_binding'], handled=self._owner_api.Path(q.get('handled', '')).name)
            if any(journal.get(k) != v for k, v in binding.items()): raise self._owner_api.Refused('release binding changed')
            owner = Owner({}, self.ledger.read_text, self.chain.read_text, state=self.state)
            block = owner.block(q['receipt']['reference']); pair = PAIR.fullmatch(block)
            if (block != q['receipt']['block'] or self._owner_api.hashlib.sha256(block.encode()).hexdigest() != grant or
                    not pair or pair[2] != q['question'] or pair[3] != 'اعتمد' or q['pending']['answer'] != 'اعتمد'):
                raise self._owner_api.Refused('approved receipt changed')
            labels = self._owner_api.json.loads(self.command(['gh', 'pr', 'view', str(pr), '-R', self._owner_api.REPO,
                                             '--json', 'labels'], timeout=30))['labels']
            if (not isinstance(labels, list) or
                    any(not isinstance(v, dict) or not isinstance(v.get('name'), str) for v in labels) or
                    sorted({v['name'] for v in labels}) != before):
                raise self._owner_api.Refused('labels changed or unknown; reset refused')
            # Save scheduling first. A crash before the journal reset still
            # leaves mutating custody, which cannot replay the label mutation.
            q.update(application='release-deferred', release_exit_code=3, release_attempts=0,
                     release_exhausted_notice=False, completion_pending=True,
                     release_reconcile_after=0, release_reconcile_attempts=0, release_retry_after=0)
            self.save(data)
            journal['phase'] = 'prepared'; save_release(self.state, pr, journal)
            self.audit('operator-release-reset', pr=pr, grant=grant, labels_unchanged=True)

    def reconcile_release(self, data, q, pr):
        """Reconcile either operation read-only; an uncertain mutation is never replayed."""
        from plan_owner import Owner, PAIR
        from pr_lifecycle import (load, release_record, release_incident,
                                  save_release, finish_release_locked)
        binding = q.get('release_binding')
        if not binding or q['pending']['answer'] != 'اعتمد': return False
        fields = self._owner_api.continue_grant(q['question']) or self._owner_api.pr_scope(q['question'])
        operation = 'continue' if self._owner_api.continue_grant(q['question']) else 'scope'
        handled = self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}"
        if q.get('handled', str(handled)) != str(handled): return False
        escalation = self.state/f'ESCALATE-{pr}'
        if escalation.is_symlink() or handled.is_symlink(): return False
        original_open = release_incident(self.state, pr, dict(binding, operation=operation))
        unrelated = not original_open and (escalation.exists() or not handled.exists())
        completed = (handled.is_file() and
                     self._owner_api.hashlib.sha256(handled.read_bytes()).hexdigest() == binding['escalation_sha256'])
        journal = release_record(self.state, pr)
        expected_journal = dict(binding, operation=operation, handled=handled.name)
        if q.get('release_generation'):
            expected_journal['release_generation'] = q['release_generation']
        if journal and any(journal.get(k) != v for k, v in expected_journal.items()):
            if unrelated:
                journal = None
            else: return False
        if completed and original_open: return False  # conflicting duplicate custody
        if journal and journal['phase'] == 'prepared' and operation == 'continue' and original_open and not completed:
            row = load(self.state, pr)
            unrelated |= (row['stopped'] or row['grant'] != binding['grant'] or row['epoch'] != binding['epoch'])
        ambiguous = q.get('application') in ('releasing', 'failed', 'release-unconfirmed')
        if original_open and not completed and not unrelated and (not journal or journal['phase'] == 'prepared'):
            if not ambiguous: return False
            if journal and journal['phase'] == 'prepared': return False  # proven before mutation
        elif not (original_open or completed or unrelated): return False
        identity = self._owner_api.hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        if binding['grant'] != identity: return False
        resumed = True
        if operation == 'continue':
            row = load(self.state, pr)
            resumed = row['grant'] == identity and row['epoch'] == binding['epoch'] and not row['stopped']
            if not resumed and not unrelated: return False
        receipt = self.state/'owner-grants'/f'{operation}-{pr}-{identity}.json'
        if receipt.parent.is_symlink() or receipt.is_symlink(): return False
        grant = self._owner_api.json.loads(receipt.read_bytes())
        expected = dict(operation=operation, repo=self._owner_api.REPO, pr=pr, evidence_url=q['receipt']['reference'])
        if operation == 'continue':
            expected.update(checkpoint=fields['checkpoint'], allowance=fields['allowance'])
            if fields['incident_sha256']: expected['incident_sha256'] = fields['incident_sha256']
        else: expected['paths'] = fields['paths']
        if grant != expected: return False
        owner = Owner({}, self.ledger.read_text, self.chain.read_text, state=self.state)
        if owner.block(q['receipt']['reference']) != q['receipt']['block']: return False
        pair = PAIR.fullmatch(q['receipt']['block'])
        if not pair or pair[2] != q['question'] or pair[3] != q['pending']['answer']: return False
        application = 'release-unrelated' if unrelated else 'release-unconfirmed'
        if unrelated and journal and journal['phase'] not in ('completed', 'unrelated'):
            # Preserve the old operation as a terminal disposition; it must not
            # hold custody over a later, separately authorized owner operation.
            journal['phase'] = 'unrelated'; journal['disposition_custody'] = 1
            save_release(self.state, pr, journal)
            finish_release_locked(self.state, pr, journal)
        if (unrelated and journal and journal['phase'] == 'unrelated' and
                type(journal.get('disposition_custody')) is int and journal['disposition_custody'] == 1):
            # A failed disposition write must not settle the outbox. Validate
            # the exact terminal binding (without check_i3's open-incident gate),
            # then retry the idempotent finish while its record is missing/bad.
            try:
                from disposition.store import _binding, _read, disposition_path
                from disposition.record import validate_disposition
                incident, resolution, generation, next_state = _binding(self.state, pr, journal)
                disposition = _read(disposition_path(self.state, pr))
                validate_disposition(disposition, incident_id=incident, resolution_id=resolution,
                                     tooling_generation=generation, next_state=next_state)
            except (OSError, ValueError, KeyError, TypeError, self._owner_api.json.JSONDecodeError):
                finish_release_locked(self.state, pr, journal)
        proven = (journal and journal['phase'] in ('verified', 'completed') and
                  isinstance(q.get('release_generation'), str) and
                  self._owner_api.re.fullmatch(r'[0-9a-f]{64}', q['release_generation']) is not None and
                  journal.get('release_generation') == q['release_generation'])
        if not unrelated and resumed and proven:
            # A crash can land after the completed journal is durable but
            # before its disposition record. Re-run the idempotent finish for
            # both open and already-renamed incidents so that success always
            # follows durable disposition custody.
            finish_release_locked(self.state, pr, journal)
            application = 'applied'
        elif not unrelated and resumed:
            # Durable exponential backoff: at most one read per minute initially,
            # rising to one per hour. Restarting the poller cannot reset it.
            if self._owner_api.time.time() < q.get('release_reconcile_after', 0): return True
            attempts = q.get('release_reconcile_attempts', 0)
            q.update(release_reconcile_attempts=attempts+1,
                     release_reconcile_after=self._owner_api.time.time()+min(3600, 60*2**min(attempts, 6)))
            self.save(data)
            try:
                snapshot = self._owner_api.json.loads(self.command(['gh', 'pr', 'view', str(pr), '-R', self._owner_api.REPO,
                                                 '--json', 'state,labels'], timeout=30))
                labels = snapshot['labels']
                generation = q.get('release_generation')
                generation_current = (isinstance(generation, str) and
                                      self._owner_api.re.fullmatch(r'[0-9a-f]{64}', generation) is not None and
                                      self.release_generation() == generation)
                if (snapshot.get('state') == 'OPEN' and generation_current and
                        isinstance(labels, list) and
                        any(not isinstance(label, dict) or not isinstance(label.get('name'), str) for label in labels)):
                    raise ValueError('invalid schedulable PR snapshot')
                names = {label['name'] for label in labels} if isinstance(labels, list) else set()
                if (snapshot.get('state') == 'OPEN' and generation_current and
                        names & {'autopilot:needs-fix', 'autopilot:prepared', 'autopilot:preparing',
                                 'autopilot:ready', 'autopilot:hold', 'autopilot:escalated'} ==
                        {'autopilot:needs-fix'}):
                    journal = dict(binding, operation=operation, handled=handled.name, phase='verified')
                    if q.get('release_generation'):
                        journal['release_generation'] = q['release_generation']
                    save_release(self.state, pr, journal); finish_release_locked(self.state, pr, journal)
                    application = 'applied'
            except (OSError, ValueError, KeyError, TypeError, AttributeError,
                    self._owner_api.ReleaseDeferred, self._owner_api.subprocess.SubprocessError):
                pass
        changed = q.get('application') != application
        q.update(application=application, completion_pending=False)
        self.save(data)
        if changed:
            q['application_message'] = self._owner_api.result_message(q)
            q.update(result_notification_pending=True, notification_pending=True)
            self.save(data)
            fields = {}
            if application == 'applied':
                operation_identity = dict(binding, operation=operation, handled=handled.name,
                                          pr=pr, repo=self._owner_api.REPO,
                                          update_id=q['pending']['update_id'])
                fields.update(
                    operation_id=self._owner_api.hashlib.sha256(
                        self._owner_api.json.dumps(operation_identity, sort_keys=True).encode()).hexdigest(),
                    phase='completion')
            self.audit(operation+'-applied' if application == 'applied' else application,
                       pr=pr, line=q['receipt']['line'], **fields)
        return True
