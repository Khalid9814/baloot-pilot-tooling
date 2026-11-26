"""Bridge: polling methods; dependencies resolve through the public entry."""


class PollingMethods:
    def backfill_continuations(self, data, *, process=True):
        from plan_owner import CHAIN, PAIR
        from owner_record import receipt
        # Validate the inventory before considering ledger entries. complete()
        # still echoes/checkpoints it, and verify_grant enforces channel evidence.
        text = self.chain.read_text()
        plan = self._owner_api.json.loads(self.plan.read_text()) if self.plan.exists() else CHAIN.seed_plan(text)
        inventory = CHAIN.inventory(self.ledger.read_text(), plan)
        CHAIN.verify(text, inventory)
        known = {q['receipt']['reference']: q for q in data['questions'].values() if 'receipt' in q}
        backfills = data.setdefault('continue_backfills', {})
        for row in inventory:
            block = self._owner_api.json.loads(row[4]); pair = PAIR.fullmatch(block)
            if not pair or not pair[2].startswith('Continue repairs for '): continue
            r = receipt(int(row[1].split('-')[0]), block); ref = r['reference']
            # A recorder can have appended the ledger before saving its receipt.
            # Leave that row to its existing operation lease, not a new backfill.
            marker = self._owner_api.re.search(r' TELEGRAM update_id=([0-9]+) ', block)
            if marker and any(q.get('status') == 'recording' and
                    str(q.get('pending', {}).get('update_id')) == marker[1]
                    for q in data['questions'].values()):
                continue
            q = known.get(ref)
            if q is not None:
                if q.get('application') != 'recorded-only': continue
                q.pop('application'); q['completion_pending'] = True
            else:
                if ref in backfills:
                    q = backfills[ref]
                    if process:
                        if self.operation_pending(q): self.complete(data, q)
                        self.notify_result(data, q)
                    continue
                q = dict(question=pair[2], receipt=r, chat_id=self.chat, completion_pending=True,
                         pending=dict(update_id='ledger-'+str(r['line']), answer=pair[3]))
                backfills[ref] = q
                self.save(data)
            # The release contract is the exact affirmative button. Historical
            # synonyms remain ledger evidence only and cannot mutate state.
            if pair[3] != 'اعتمد':
                q.update(application='refused', completion_pending=False)
            elif self._owner_api.continue_grant(pair[2]) is None:
                q.update(application='refused', completion_pending=False)
                self.audit('continue-refused', line=r['line'], reason='non-canonical-question')
            elif process:
                self.complete(data, q)
            if process: self.notify_result(data, q)
            self.save(data)

    def ask_stopped_continuations(self, submit=None):
        from owner_continuation import ask_stopped
        paths = sorted(self.state.glob('pr-lifecycle-*.json'))
        if paths:
            start = getattr(self, 'continuation_cursor', 0) % len(paths)
            self.continuation_cursor = (start + min(16, len(paths))) % len(paths)
            paths = paths[start:] + paths[:start]
        for path in paths:
            match = self._owner_api.re.fullmatch(r'pr-lifecycle-([1-9][0-9]*)\.json', path.name)
            if not match or path.is_symlink(): continue
            pr = int(match[1])
            def run(pr=pr):
                try:
                    ask_stopped(self.state, pr)
                except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError):
                    self.audit('continue-ask-refused', pr=pr)
            if submit is None:
                run()
            else:
                submit(pr, run)

    def operation_pending(self, q):
        if q.get('status') in ('sending', 'sent', 'uncertain'): return False
        binding = q.get('release_binding')
        scope = (isinstance(binding, dict) and binding.get('operation') == 'scope' and
                 q.get('completion_pending') is True)
        return (scope or q.get('completion_pending') or self.deferred_release(q)
                or self.exhausted_notice_pending(q) or self.reconciliation_pending(q))

    def run_operation(self, section, key):
        # Kernel lease: another poller cannot run the same row. Death releases
        # the lease; durable recording/consumption/release phases own recovery.
        name = self._owner_api.hashlib.sha256((section+'\n'+key).encode()).hexdigest()
        fd = self._owner_api.os.open(self.state/('.owner-operation-'+name+'.lock'),
                     self._owner_api.os.O_RDWR | self._owner_api.os.O_CREAT | self._owner_api.os.O_NOFOLLOW, 0o600)
        try:
            try: self._owner_api.fcntl.flock(fd, self._owner_api.fcntl.LOCK_EX | self._owner_api.fcntl.LOCK_NB)
            except BlockingIOError: return
            with self._owner_api.locked(self.state/'.owner-telegram.lock'):
                data = self.load()
            q = data.get(section, {}).get(key)
            if q is None: return
            self.operation.target = (section, key)
            if q.get('status') == 'recording': self.finish(data, q)
            else:
                if section == 'questions':
                    from owner_telegram_parts import correction
                    if correction.recovery_eligible(self, q): q['notification_pending'] = True
                if self.operation_pending(q): self.complete(data, q)
                if section == 'questions':
                    if q.get('notification_pending'): self.notify(data, q)
                else: self.notify_result(data, q)
        finally:
            self.operation.target = None
            self._owner_api.os.close(fd)

    def dispatch_operations(self, *, wait):
        for target, future in list(self.futures.items()):
            if future.done():
                del self.futures[target]
                try: future.result()
                except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError):
                    self.audit('refused', reason='operation-recovery')
        if not self.futures and self.executor is not None:
            self.executor.shutdown(wait=True)
            self.executor = None
        with self._owner_api.locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            from owner_telegram_parts import correction
            targets = [(section, key) for section in ('questions', 'continue_backfills', 'scope_backfills')
                       for key, q in data.get(section, {}).items()
                       if q.get('status') == 'recording' or self.operation_pending(q)
                       or q.get('notification_pending') or q.get('result_notification_pending')
                       or (section == 'questions' and correction.recovery_eligible(self, q))]
            continuations = [path for path in self.state.glob('pr-lifecycle-*.json')
                             if not path.is_symlink() and self._owner_api.re.fullmatch(
                                 r'pr-lifecycle-([1-9][0-9]*)\.json', path.name)]
        operation_limit = 64 - min(16, len(continuations))
        selected = []
        if targets:
            start = getattr(self, 'operation_cursor', 0) % len(targets)
            ordered = targets[start:] + targets[:start]
        else:
            ordered = []
        scanned = 0
        for index, target in enumerate(ordered):
            if target in self.futures:
                scanned = index + 1
                continue
            running = sum(not future.done() for future in self.futures.values())
            if running >= operation_limit:
                break
            if self.executor is None:
                self.executor = self._owner_api.ThreadPoolExecutor(
                    max_workers=64, thread_name_prefix='owner-operation')
            future = self.executor.submit(self.run_operation, *target)
            self.futures[target] = future
            selected.append(future)
            scanned = index + 1
        if targets and scanned:
            self.operation_cursor = (start + scanned) % len(targets)
        if wait:
            for future in selected:
                future.result()
            for target, future in list(self.futures.items()):
                if future in selected:
                    del self.futures[target]
        if not self.futures and self.executor is not None:
            self.executor.shutdown(wait=True)
            self.executor = None
        return selected

    def poll_once(self, *, wait=True):
        self.connect()
        # Only one intake owns getUpdates/offset at a time; long polling never
        # holds the outbox lock used by question delivery or operation saves.
        with self._owner_api.locked(self.state/'.owner-intake.lock'):
            with self._owner_api.locked(self.state/'.owner-telegram.lock'):
                offset = self.load()['offset']
            updates = self.call('getUpdates', dict(offset=offset, timeout=25,
                                allowed_updates=['callback_query', 'message']))
            with self._owner_api.locked(self.state/'.owner-telegram.lock'):
                self.receive_updates(updates)
        with self._owner_api.locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            try: self.backfill_continuations(data, process=False)
            except (OSError, ValueError, KeyError, TypeError):
                self.audit('refused', reason='backfill-inventory')
            try:
                from owner_telegram_parts.scope_backfill import adopt
                adopt(self, data)
            except (OSError, ValueError, KeyError, TypeError):
                # Inventory failures do not establish that a legacy scope
                # receipt exists. Per-receipt refusals are audited by adopt().
                pass
        from owner_telegram_parts.clarification import dispatch
        selected = list(self.dispatch_operations(wait=False))

        def reap():
            for key, future in list(self.futures.items()):
                if future.done():
                    del self.futures[key]
                    try:
                        future.result()
                    except (OSError, ValueError, KeyError, TypeError,
                            self._owner_api.subprocess.SubprocessError):
                        self.audit('refused', reason='operation-recovery')
            if not self.futures and self.executor is not None:
                self.executor.shutdown(wait=True)
                self.executor = None

        def submit(key, callback):
            reap()
            if key in self.futures:
                return True
            running = sum(not future.done() for future in self.futures.values())
            if running >= 64:
                self.audit('task-deferred', reason='executor-capacity', task=str(key))
                return False
            if self.executor is None:
                self.executor = self._owner_api.ThreadPoolExecutor(
                    max_workers=64, thread_name_prefix='owner-operation')
            try:
                future = self.executor.submit(callback)
            except RuntimeError:
                self.audit('task-deferred', reason='executor-submit-refused', task=str(key))
                return False
            self.futures[key] = future
            selected.append(future)
            return True

        def submit_stopped(pr, callback):
            submit(('ask-stopped', pr), callback)

        if wait:
            for future in selected:
                future.result()
            for key, future in list(self.futures.items()):
                if future in selected:
                    del self.futures[key]
            reap()
            selected = []
            if not submit(('clarification',), lambda: dispatch(self)):
                dispatch(self)
        else:
            dispatch(self)
        self.ask_stopped_continuations(submit=submit_stopped)
        if wait:
            for future in selected:
                future.result()
            for key, future in list(self.futures.items()):
                if future in selected:
                    del self.futures[key]
            reap()

    def receive_updates(self, updates):
        data = self.load()
        for update in updates:
            uid = update.get('update_id')
            if type(uid) is not int or uid < 0:
                self.audit('refused', reason='invalid-update-id'); continue
            if uid < data['offset']:
                callback = update.get('callback_query')
                if isinstance(callback, dict): self.acknowledge(data, callback.get('id'), uid)
                self.audit('refused', reason='replay', update_id=uid); continue
            try:
                if 'callback_query' not in update:
                    q, pending = self.typed_reply(data, update)
                else:
                    q, pending = self.button_reply(data, update)
            except (KeyError, TypeError, ValueError) as error:
                callback = update.get('callback_query')
                if isinstance(callback, dict): self.acknowledge(data, callback.get('id'), uid)
                reasons = {'message-shape', 'not-a-reply', 'owner-or-chat', 'message-id', 'reply-message-id',
                           'message-before-question', 'message-replay', 'reply-question',
                           'already-answered', 'question-not-sent', 'question-bytes',
                           'typed authority/choice answer refused', 'typed answer too long',
                           'typed conversational answer refused',
                           'nonce', 'answer-contract', 'already-answered-or-not-sent',
                           'callback-id', 'callback-replay',
                           'owner fields must be nonempty without guillemets/control characters',
                           'Telegram owner fields must be single lines',
                           'owner header must be a single line and continuations cannot introduce ledger entries',
                           'reserved owner header token', 'question must name PR, head and diff'}
                # Only static validation codes, never arbitrary exception text or message bytes.
                detail = str(error) if isinstance(error, ValueError) and str(error) in reasons else 'malformed-update'
                if isinstance(error, KeyError) and error.args[0] in ('message', 'reply_to_message', 'from', 'chat', 'id', 'message_id', 'text'):
                    detail = 'missing-field:'+error.args[0]
                self.audit('refused', reason='callback-validation' if 'callback_query' in update else 'typed-validation',
                           validation_reason=detail, update_id=uid)
                if 'callback_query' not in update: self.notify_typed_refusal(update, detail)
            else:
                raw = getattr(update, 'raw', self._owner_api.json.dumps(update, ensure_ascii=False, separators=(',', ':')).encode())
                q['pending'] = dict(raw=raw.decode('utf-8'), update_id=uid, **pending)
                q['status'] = 'recording'
                if pending.get('kind') == 'text': data.setdefault('typed_message_ids', []).append(pending['message_id'])
                self.save(data)
                self.acknowledge(data, pending['callback_id'], uid, accepted=True)
            data['offset'] = uid+1; self.save(data)

    def button_reply(self, data, update):
        c = update['callback_query']; message = c['message']
        match = self._owner_api.re.fullmatch(r'ot:([0-9a-f]{32}):([arAB])', c['data'])
        if not match: raise self._owner_api.Refused('nonce')
        matches = [q for q in data['questions'].values() if q['nonce'] == match[1]]
        if len(matches) != 1: raise self._owner_api.Refused('nonce')
        q = matches[0]
        if match[2] not in self._owner_api.callback_answers(q['question']): raise self._owner_api.Refused('answer-contract')
        if (type(c['from']['id']) is not int or c['from']['id'] != self.chat or
            type(message['chat']['id']) is not int or message['chat']['id'] != self.chat or q['chat_id'] != self.chat):
            raise self._owner_api.Refused('owner-or-chat')
        if q['status'] != 'sent': raise self._owner_api.Refused('already-answered-or-not-sent')
        if type(message['message_id']) is not int or message['message_id'] != q['message_id']: raise self._owner_api.Refused('message-id')
        if self._owner_api.hashlib.sha256(q['question'].encode()).hexdigest() != q['question_sha256'] or message.get('text') != q['question']:
            raise self._owner_api.Refused('question-bytes')
        if not isinstance(c['id'], str) or not c['id']: raise self._owner_api.Refused('callback-id')
        if c['id'] in data.get('callback_acks', []): raise self._owner_api.Refused('callback-replay')
        return q, dict(callback_id=c['id'], answer=self._owner_api.callback_answers(q['question'])[match[2]])
