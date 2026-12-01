"""Bridge: delivery methods; dependencies resolve through the public entry."""


class DeliveryMethods:
    def ask(self, key, question, *, context=None, attempt=1):
        if type(attempt) is not int or attempt < 1:
            raise self._owner_api.Refused('invalid owner ask attempt')
        self._owner_api.safe_fields(key, question, 'اعتمد')
        if len(question.encode('utf-16-le'))//2 > 3900: raise self._owner_api.Refused('question too long for Telegram and receipt')
        from owner_telegram_parts.selection_context import validate, serialized, digest, messages
        context_sha = None
        if context is not None:
            try:
                context = validate(key, question, context)
                context_sha = digest(serialized(context))
            except (ValueError, TypeError, UnicodeError) as error:
                raise self._owner_api.Refused(str(error)) from None
        self.connect()
        scope_incident = ''
        fields = self._owner_api.pr_scope(question)
        if fields:
            from pr_lifecycle import scope_blocker
            # Read an exact snapshot for the question; binding is checked again
            # under the release mutex before any mutation. Delivery never waits
            # behind a release's readback or worker/claim locks.
            escalation = self.state/f"ESCALATE-{fields['pr']}"
            if escalation.is_file() and not escalation.is_symlink():
                raw = escalation.read_bytes()
                if scope_blocker(raw, fields['pr'], fields['paths']):
                    scope_incident = self._owner_api.hashlib.sha256(raw).hexdigest()
        with self._owner_api.locked(self.state/'.owner-telegram.lock'):
            data = self.load()
            qid = self._owner_api.hashlib.sha256(key.encode()).hexdigest()
            storage_id = qid if attempt == 1 else f'{qid}:attempt:{attempt}'
            qhash = self._owner_api.hashlib.sha256(question.encode()).hexdigest()
            q = data['questions'].get(storage_id)
            if q:
                if q['key'] != key or q['question_sha256'] != qhash or q['question'] != question:
                    raise self._owner_api.Refused('question id already binds different exact bytes; use a fresh key')
                if q.get('context_sha256') != context_sha or q.get('context') != context:
                    raise self._owner_api.Refused('question id already binds different candidate context; reconcile delivery')
                if q['status'] in ('sent', 'recording', 'answered'): return q
                if q['status'] in ('sending', 'uncertain'):
                    if attempt > 1:
                        raise self._owner_api.Refused('delivery failed/uncertain; automatic resend disabled')
                    raise self._owner_api.Refused(
                        'delivery blocked after failed/uncertain attempt; operator reconciliation required'
                    )
                raise self._owner_api.Refused('delivery blocked after failed/uncertain attempt; operator reconciliation required')
            q = dict(id=qid, key=key, question=question, question_sha256=qhash,
                     nonce=self._owner_api.secrets.token_hex(16), chat_id=self.chat, status='sending')
            if context is not None:
                q.update(context=context, context_sha256=context_sha, context_message_ids=[],
                         context_messages=messages(context))
                q['context_payload_sha256'] = digest(serialized(q['context_messages']))
            if scope_incident: q['scope_incident_sha256'] = scope_incident
            data['questions'][storage_id] = q
            self.save(data)  # durable intent BEFORE sending
            try:
                # Same durable intent covers both sends. An uncertain explanation
                # or question send blocks automatic replay, as before.
                explanation = self._owner_api.arabic_explanation(question)
                while explanation:
                    part = explanation.encode('utf-16-le')[:7800].decode('utf-16-le', errors='ignore')
                    self.send_question(dict(chat_id=self.chat, text=part))
                    explanation = explanation[len(part):]
                for part in q.get('context_messages', []):
                    sent = self.send_question(dict(chat_id=self.chat, text=part))
                    q['context_message_ids'].append(sent['message_id'])
                    self.save(data)  # preserve each confirmed part before the next send/buttons
                answers = self._owner_api.callback_answers(question)
                payload = dict(chat_id=self.chat, text=question)
                if answers:
                    payload['reply_markup'] = dict(inline_keyboard=[[dict(
                        text=({'A':'A (Codex)', 'B':'B (Claude)'}.get(code, text)),
                        callback_data='ot:'+q['nonce']+':'+code) for code, text in answers.items()]])
                response = self.send_question(payload)
            except Exception:
                q['status'] = 'uncertain'; self.save(data)
                self.audit('refused', reason='delivery-uncertain', question_id=qid)
                raise self._owner_api.Refused('delivery failed/uncertain; automatic resend disabled') from None
            q.update(status='sent', message_id=response['message_id']); self.save(data)
            self.audit('sent', question_id=qid, message_id=q['message_id'])
            return q

    def send_question(self, payload):
        response = self.call('sendMessage', payload)
        if (type(response.get('message_id')) is not int or response['message_id'] <= 0 or
            response.get('chat', {}).get('id') != self.chat or response.get('text') != payload['text']):
            raise self._owner_api.Refused('unexpected sent message identity/bytes')
        return response

    def archive(self, uid, raw):
        root = self.state/'owner-telegram'
        if root.is_symlink(): raise self._owner_api.Refused('symlinked Telegram archive')
        root.mkdir(mode=0o700, exist_ok=True)
        path = root/(str(uid)+'.json')
        try: fd = self._owner_api.os.open(path, self._owner_api.os.O_WRONLY | self._owner_api.os.O_CREAT | self._owner_api.os.O_EXCL | self._owner_api.os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != raw or self._owner_api.stat.S_IMODE(path.stat().st_mode) != 0o600:
                raise self._owner_api.Refused('Telegram archive collision')
            return
        with self._owner_api.os.fdopen(fd, 'wb') as f: f.write(raw); f.flush(); self._owner_api.os.fsync(f.fileno())
        self._owner_api.syncdir(root)

    def acknowledge(self, data, callback_id, uid, accepted=False):
        if not isinstance(callback_id, str) or not callback_id: return
        done = data.setdefault('callback_acks', [])
        if callback_id in done: return
        # Reserve once before transport, including uncertain outcomes. Never put
        # expiring callback acknowledgements in the durable notification retry.
        done.append(callback_id); self.save(data)
        text = 'تم الاستلام، جارٍ التسجيل والتطبيق' if accepted else 'تعذّر قبول هذا الرد.'
        try: self.call('answerCallbackQuery', dict(callback_query_id=callback_id, text=text), attempts=1)
        except self._owner_api.Refused: self.audit('notification-failed', method='answerCallbackQuery', update_id=uid)

    def finish(self, data, q):
        if self.origin == 'worker':
            raise self._owner_api.Refused('worker origin cannot acknowledge or archive Telegram updates')
        pending = q['pending']; raw = pending['raw'].encode('utf-8'); uid = pending['update_id']
        marker = (f"TELEGRAM update_id={uid} message_id={q['message_id']} from={q['chat_id']} "
                  f"raw_sha256={self._owner_api.hashlib.sha256(raw).hexdigest()} question_sha256={q['question_sha256']}")
        with self._owner_api.locked(self.state/'.owner-telegram.lock'):
            current = self.load()
            # Match the exact delivery entry: renewed attempts share the question id.
            storage_key = next((key for key, row in data.get('questions', {}).items() if row is q), None)
            stored = current.get('questions', {}).get(storage_key)
            if stored and stored.get('status') in ('worker-recording', 'answered'):
                raise self._owner_api.Refused('owner question already answered or recording')
        self.acknowledge(data, pending['callback_id'], uid, accepted=True)
        self.archive(uid, raw)
        receipt = self._owner_api.record(
            self.ledger, self.chain, self.plan, q['key'], q['question'], pending['answer'],
            marker, origin=self.origin, state=self.state)
        q.update(status='answered', receipt=receipt, notification_pending=True)
        if pending.get('kind') == 'text': q['text_ack_pending'] = True
        q.setdefault('completion_pending', True)
        self.save(data)
        self.audit('recorded', update_id=uid, line=receipt['line'])
        self.complete(data, q)
        self.notify(data, q)

    def failure(self, event, q, reason):
        self.audit(event, update_id=q['pending']['update_id'], line=q['receipt']['line'], reason=reason)
        path = self.state.parent/'baloot-log.txt'
        fd = self._owner_api.os.open(path, self._owner_api.os.O_APPEND | self._owner_api.os.O_CREAT | self._owner_api.os.O_WRONLY | self._owner_api.os.O_NOFOLLOW, 0o600)
        with self._owner_api.os.fdopen(fd, 'a') as f:
            f.write(f"{self._owner_api.time.strftime('%Y-%m-%dT%H:%M:%SZ', self._owner_api.time.gmtime())} [owner-telegram] {event} ledger line {q['receipt']['line']}: {reason}\n")
            f.flush(); self._owner_api.os.fsync(f.fileno())
