"""Bridge: continuation methods; dependencies resolve through the public entry."""


class ContinuationMethods:
    def continue_release_binding(self, q, pr):
        """Revalidate the already consumed grant; never transact another epoch."""
        from plan_owner import PAIR
        from owner_continuation import verify_grant
        from pr_lifecycle import load
        from repair_lifecycle.rounds import current as repair_count
        from repair_lifecycle.checkpoints import question_checkpoint
        from repair_lifecycle.api import read_limit
        row = load(self.state, pr)
        fields = self._owner_api.continue_grant(q['question'])
        pair = PAIR.fullmatch(q['receipt']['block'])
        if fields is None or q['pending']['answer'] != 'اعتمد' or row['stopped']:
            raise self._owner_api.Refused('deferred continuation is no longer authorized')
        identity = self._owner_api.hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        marker = self.state/f'owner-continue-{pr}'
        receipt = self.state/'owner-grants'/f'continue-{pr}-{identity}.json'
        if (marker.is_symlink() or receipt.is_symlink() or receipt.parent.is_symlink() or
            row['grant'] != identity or receipt.read_bytes() != marker.read_bytes()):
            raise self._owner_api.Refused('deferred continuation grant/receipt differs')
        grant = self._owner_api.json.loads(marker.read_bytes())
        if grant['evidence_url'] != q['receipt']['reference']:
            raise self._owner_api.Refused('deferred continuation belongs to another question')
        current = repair_count(self.state,pr,row)
        cap = read_limit(self.state)
        if pair is None or pair[3] != 'اعتمد':
            raise self._owner_api.Refused(
                'continuation approval must be literal اعتمد; fresh Telegram approval required')
        verified, _ = verify_grant(self.state, pr, current, cap, row.get('incident_sha256', ''),
                                   self._owner_api.REPO, ledger=self.ledger, chain=self.chain)
        if verified != identity or question_checkpoint(self.state,pr,row) != fields['checkpoint']:
            raise self._owner_api.Refused('deferred continuation checkpoint/grant differs')
        escalation = self.state/f'ESCALATE-{pr}'
        if escalation.is_symlink() or not escalation.is_file():
            raise self._owner_api.Refused('regular open escalation required')
        return dict(grant=identity, epoch=row['epoch'], escalation_sha256=self._owner_api.hashlib.sha256(escalation.read_bytes()).hexdigest())

    def release_generation(self):
        try:
            from code_generation import source_generation
            return source_generation(self._owner_api.SUP.parent.parent)['generation']
        except (ImportError, OSError, ValueError, KeyError, self._owner_api.subprocess.SubprocessError):
            raise self._owner_api.ReleaseDeferred('tooling code generation unavailable; release deferred') from None

    def attempt_generation(self, q):
        if q.get('release_generation'): return q['release_generation']
        # Pre-upgrade exact-sync diagnostics include unhold.sh's source generation.
        match = self._owner_api.re.search(r'expected_generation=([0-9a-f]{64})(?:;|\s|$)', q.get('release_error', ''))
        return match[1] if match else None

    def renewable_release(self, q):
        # Only explicit pre-mutation deferrals may renew. A code deployment is
        # diagnostic context, never a dependency recovery signal.
        return (q.get('application') == 'release-deferred' and q.get('release_exit_code', 3) == 3
                and bool(q.get('release_binding')) and bool(q.get('handled'))
                and bool(q.get('release_retry_after'))
                and self._owner_api.time.time() >= q['release_retry_after'])

    def park_release(self, data, q):
        if (q.get('application') == 'release-deferred' and q.get('release_attempts', 0) >= 3
                and not q.get('release_retry_after')):
            parks = q.get('release_parks', 0)
            q.update(release_parks=parks+1,
                     release_retry_after=self._owner_api.time.time()+min(3600, 60*2**min(parks, 6)))
            self.save(data)

    def deferred_release(self, q):
        if self._owner_api.continue_grant(q['question']) is None and self._owner_api.pr_scope(q['question']) is None: return False
        if q.get('application') == 'release-deferred':
            if q.get('release_exit_code', 3) != 3: return False
            if q.get('release_attempts', 0) < 3: return True
            return self.renewable_release(q)
        if q.get('application') in ('releasing', 'failed') and q.get('release_binding'):
            from pr_lifecycle import release_record
            fields = self._owner_api.continue_grant(q['question']) or self._owner_api.pr_scope(q['question'])
            journal = release_record(self.state, fields['pr'])
            if journal and journal.get('phase') == 'prepared': return True
        # Upgrade the old, explicitly deferred transaction (including L3000).
        # The release path still verifies chain, receipt, lifecycle and incident.
        fields = self._owner_api.continue_grant(q['question'])
        if fields is None: return False
        expected = str(self.state/f"ESCALATE-{fields['pr']}.handled-telegram-{q['pending']['update_id']}")
        return (q.get('application') == 'failed' and q.get('handled') == expected and
                q.get('application_message') == 'تم استلام الاعتماد لكن تعذّر تطبيقه: PR state changed during sync; release deferred')

    def apply_continue(self, data, q, fields):
        try: self.consume_continue(data, q, fields)
        except self._owner_api.ConsumptionPending: raise
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.audit('continue-refused', pr=fields['pr'], line=q['receipt']['line'], reason=str(error))
            raise

    def consume_continue(self, data, q, fields):
        from plan_owner import PAIR
        from owner_continuation import verify_grant, incident_digest, question
        from pr_lifecycle import load, apply_locked, continuation_target
        from repair_lifecycle.rounds import current as repair_count
        from repair_lifecycle.checkpoints import question_checkpoint
        from repair_lifecycle.api import read_limit
        pr = fields['pr']; marker = self.state/f'owner-continue-{pr}'
        intent_path = self.state/f'.owner-consume-{pr}.json'
        identity = self._owner_api.hashlib.sha256(q['receipt']['block'].encode()).hexdigest()
        if q.get('release_binding') and not intent_path.exists():
            expected = str(self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}")
            if q.get('handled') != expected: raise self._owner_api.Refused('continuation replay refused: outbox identity differs')
            self.release(data, q, pr, 'continue'); return
        with self._owner_api.locked(self.state/'.claimlock.mutex'):
            row = load(self.state, pr)
            current = repair_count(self.state,pr,row)
            cap = read_limit(self.state)
            pair = PAIR.fullmatch(q['receipt']['block'])
            if pair is None or pair[3] != 'اعتمد':
                raise self._owner_api.Refused(
                    'continuation approval must be literal اعتمد; fresh Telegram approval required')
            if intent_path.is_symlink(): raise self._owner_api.Refused('symlink consumption intent')
            intent = self._owner_api.json.loads(intent_path.read_bytes()) if intent_path.exists() else None
            if intent is None:
                if q.get('application') is not None: raise self._owner_api.Refused('continuation replay refused')
                incident = incident_digest(self.state, pr, row.get('incident_sha256', ''))
                if q['question'] != question(self._owner_api.REPO, pr, fields['checkpoint'], fields['allowance'], incident):
                    raise self._owner_api.Refused('non-canonical continuation: required incident hash missing or different')
                if not row['stopped'] or fields['checkpoint'] != question_checkpoint(self.state,pr,row):
                    raise self._owner_api.Refused('continuation replay or checkpoint differs')
                escalation = self.state/f'ESCALATE-{pr}'
                if escalation.is_symlink() or not escalation.is_file(): raise self._owner_api.Refused('regular open escalation required')
                handled = self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}"
                if handled.exists() or handled.is_symlink(): raise self._owner_api.Refused('continuation replay refused: handled escalation exists')
                receipts = self.state/'owner-grants'
                receipt = receipts/f'continue-{pr}-{identity}.json'
                if receipts.is_symlink() or receipt.exists() or receipt.is_symlink() or marker.is_symlink():
                    raise self._owner_api.Refused('continuation replay refused')
                grant = dict(allowance=fields['allowance'], checkpoint=fields['checkpoint'],
                             evidence_url=q['receipt']['reference'], operation='continue', pr=pr, repo=self._owner_api.REPO)
                if incident: grant['incident_sha256'] = incident
                target = continuation_target(row, identity)
                intent = dict(grant=grant, identity=identity, old=row, target=target,
                              previous=marker.read_bytes().hex() if marker.exists() else None,
                              binding=dict(grant=identity, epoch=target['epoch'],
                                  escalation_sha256=self._owner_api.hashlib.sha256(escalation.read_bytes()).hexdigest()))
                try: self._owner_api.atomic(intent_path, self._owner_api.json.dumps(intent, sort_keys=True).encode())
                except OSError as error: raise self._owner_api.ConsumptionPending(str(error)) from error
            if (intent['identity'] != identity or intent['grant']['evidence_url'] != q['receipt']['reference'] or
                    row not in (intent['old'], intent['target']) or fields['checkpoint'] != question_checkpoint(self.state,pr,row)):
                raise self._owner_api.Refused('consumption intent conflicts with current checkpoint/epoch')
            escalation = self.state/f'ESCALATE-{pr}'
            if (escalation.is_symlink() or not escalation.is_file() or
                    self._owner_api.hashlib.sha256(escalation.read_bytes()).hexdigest() != intent['binding']['escalation_sha256']):
                raise self._owner_api.Refused('consumption incident changed')
            try:
                raw = self._owner_api.json.dumps(intent['grant'], sort_keys=True).encode()
                if not marker.exists() or marker.read_bytes() != raw: self._owner_api.atomic(marker, raw)
                try:
                    verified, _ = verify_grant(self.state, pr, current, cap,
                        fields['incident_sha256'], self._owner_api.REPO, ledger=self.ledger, chain=self.chain)
                    if verified != identity: raise self._owner_api.Refused('continuation evidence differs')
                except ValueError:
                    # A refused authority check has not consumed anything.
                    if row == intent['old']:
                        if intent['previous'] is None: marker.unlink(missing_ok=True); self._owner_api.syncdir(self.state)
                        else: self._owner_api.atomic(marker, bytes.fromhex(intent['previous']))
                        intent_path.unlink(); self._owner_api.syncdir(self.state)
                    raise
                receipts = self.state/'owner-grants'
                if receipts.is_symlink(): raise self._owner_api.Refused('symlink grant receipts')
                receipts.mkdir(exist_ok=True); self._owner_api.syncdir(self.state)
                receipt = receipts/f'continue-{pr}-{identity}.json'
                if receipt.is_symlink() or (receipt.exists() and receipt.read_bytes() != raw):
                    raise self._owner_api.Refused('consumption receipt conflicts')
                if not receipt.exists(): self._owner_api.atomic(receipt, raw)
                # A prior rename may be visible despite a failed directory fsync.
                # Reestablish receipt durability before making the epoch durable.
                self._owner_api.syncdir(receipts)
                # Same grant repairs compatibility on replay without advancing epoch.
                resumed = apply_locked(self.state, pr, 'continue', grant=identity)
                if resumed != intent['target']: raise self._owner_api.Refused('consumption target differs')
                q['release_binding'] = intent['binding']
                q['handled'] = str(self.state/f"ESCALATE-{pr}.handled-telegram-{q['pending']['update_id']}")
                self.save(data)
                intent_path.unlink(); self._owner_api.syncdir(self.state)
            except OSError as error:
                raise self._owner_api.ConsumptionPending(str(error)) from error
        self.release(data, q, pr, 'continue')

    def release_deferred(self, q, error):
        q.pop('release_retry_after', None)
        q.update(application='release-deferred', release_error=str(error), release_exit_code=3,
                 application_message=f'تم تسجيل الاعتماد؛ أُجّل التحرير وسيُعاد التحقق: {error}')
        self.failure('release-deferred', q, str(error))

    def exhausted_notice_pending(self, q):
        return (q.get('application') == 'release-deferred' and q.get('release_attempts', 0) >= 3
                and not q.get('release_exhausted_notice'))

    def deferred_reason(self, q):
        if q.get('release_error'): return q['release_error']
        # Older pollers discarded the final diagnostic from the outbox message.
        # Recover the last recorded reason for THIS decision, without a release.
        try:
            for line in reversed((self.state/'owner-telegram.audit.jsonl').read_text().splitlines()):
                try: row = self._owner_api.json.loads(line)
                except ValueError: continue
                if not isinstance(row, dict): continue
                if (row.get('event') == 'release-deferred' and row.get('line') == q['receipt']['line']
                        and row.get('update_id') == q['pending']['update_id'] and isinstance(row.get('reason'), str)):
                    return row['reason']
        except OSError: pass
        return q.get('application_message', 'release diagnostic unavailable')
