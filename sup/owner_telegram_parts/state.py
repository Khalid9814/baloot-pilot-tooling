"""Bridge: state methods; dependencies resolve through the public entry."""
# LIBRARY_ADMISSION: row merge | stdlib dict 3.12 | get | docs checked 2026-11-27 | sup/owner_telegram_parts/state.py


class StateMethods:
    def audit(self, event, **fields):
        if 'ts' in fields:
            raise ValueError('audit ts is reserved')
        ts = self._owner_api.time.strftime('%Y-%m-%dT%H:%M:%SZ', self._owner_api.time.gmtime())
        # Deliberately omit raw exceptions, request/response bodies, URLs and config values.
        path = self.state/'owner-telegram.audit.jsonl'
        fd = self._owner_api.os.open(path, self._owner_api.os.O_APPEND | self._owner_api.os.O_CREAT | self._owner_api.os.O_WRONLY | self._owner_api.os.O_NOFOLLOW, 0o600)
        with self._owner_api.os.fdopen(fd, 'a') as f:
            f.write(self._owner_api.json.dumps(dict(event=event, ts=ts, **fields), sort_keys=True)+'\n'); f.flush(); self._owner_api.os.fsync(f.fileno())

    def connect(self):
        try: token, self.chat = self._owner_api.config(self.config_path)
        except self._owner_api.Refused:
            self.audit('refused', reason='config'); raise
        self.transport = self.injected_transport if self.injected_transport is not None else self._owner_api.Transport(token)

    def load(self):
        if self.store.is_symlink(): raise self._owner_api.Refused('symlinked owner Telegram state')
        return self._owner_api.json.loads(self.store.read_bytes()) if self.store.exists() else dict(offset=0, questions={})

    def save(self, data):
        import copy
        import time
        from owner_telegram_parts.operation_state import MANAGED, PHASES, derive_operation

        target = getattr(self.operation, 'target', None)
        if target:
            # A worker owns exactly one row. Intake owns offsets/acks and ask()
            # owns new questions; merge against their latest durable snapshot.
            section, key = target
            with self._owner_api.locked(self.state/'.owner-telegram.lock'):
                latest = self.load()
                if not isinstance(latest, dict):
                    latest = {}
                incoming = data[section][key]
                current = latest.get(section, {}).get(key, {})
                # An in-flight notification worker may have loaded its snapshot
                # before correction intake. Preserve a newer atomic correction
                # recording intent until a worker loaded from that intent finishes it.
                correction_recording = (current.get('correction_used') is True and
                    current.get('status') == 'recording' and
                    current.get('pending', {}).get('kind') == 'text')
                same_recording = (incoming.get('pending', {}).get('update_id') ==
                    current.get('pending', {}).get('update_id'))
                if not (correction_recording and not same_recording):
                    for field in ('clarification', 'clarification_parent'):
                        if field in current and incoming.get(field) != current[field]:
                            incoming[field] = current[field]
                    latest.setdefault(section, {})[key] = incoming
                if section == 'questions' and latest.get(section, {}).get(key) is incoming:
                    prior = current or None
                    status = incoming.get('status')
                    if status is not None:
                        if (status not in MANAGED or
                                (incoming.get('phase') is not None and incoming.get('phase') not in PHASES) or
                                (prior and prior.get('phase') is not None and prior.get('phase') not in PHASES)):
                            raise self._owner_api.Refused('operation state unavailable')
                        try:
                            from owner_telegram_parts.correction import recovery_eligible

                            now = time.time()
                            timestamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                            flags = (
                                self.operation_pending(incoming),
                                incoming.get('notification_pending') is True,
                                incoming.get('result_notification_pending') is True,
                                incoming.get('text_ack_pending') is True,
                                recovery_eligible(self, incoming),
                            )
                            fields = derive_operation(incoming, prior, timestamp, now, flags)
                        except Exception:
                            fallback = {'id': incoming.get('id'), 'status': status}
                            timestamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                            fields = derive_operation(
                                fallback, None, timestamp, time.time(), (False, False, False, False, False)
                            )
                            fields.pop('last_transition_at', None)
                            incoming.pop('last_transition_at', None)
                        incoming.update(fields)
                latest['callback_acks'] = list(dict.fromkeys(
                    latest.get('callback_acks', [])+data.get('callback_acks', [])))
                raw = self._owner_api.json.dumps(latest, ensure_ascii=False, sort_keys=True).encode()
                self._owner_api.atomic(self.store, raw)
        else:
            durable = self.load()
            durable_questions = durable.get('questions') if isinstance(durable, dict) else None
            if not isinstance(durable_questions, dict):
                durable_questions = {}
            snapshot = copy.deepcopy(data)
            staged = []
            for key, incoming in snapshot.get('questions', {}).items():
                prior = durable_questions.get(key)
                if prior is not None and prior.get('status') == incoming.get('status'):
                    continue
                if incoming.get('status') not in MANAGED:
                    continue
                try:
                    from owner_telegram_parts.correction import recovery_eligible

                    if incoming.get('phase') is not None and incoming.get('phase') not in PHASES:
                        raise ValueError('operation state unavailable')
                    now = time.time()
                    timestamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                    flags = (
                        self.operation_pending(incoming),
                        incoming.get('notification_pending') is True,
                        incoming.get('result_notification_pending') is True,
                        incoming.get('text_ack_pending') is True,
                        recovery_eligible(self, incoming),
                    )
                    fields = derive_operation(incoming, prior, timestamp, now, flags)
                    reset_age = False
                except Exception:
                    fallback = {'id': incoming.get('id'), 'status': incoming.get('status')}
                    timestamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                    fields = derive_operation(
                        fallback, None, timestamp, time.time(), (False, False, False, False, False)
                    )
                    fields.pop('last_transition_at', None)
                    reset_age = True
                staged.append((data['questions'][key], fields, reset_age))
            for original, fields, reset_age in staged:
                if reset_age:
                    original.pop('last_transition_at', None)
                original.update(fields)
            raw = self._owner_api.json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
            self._owner_api.atomic(self.store, raw)

    def call(self, method, payload, attempts=4):
        for attempt in range(attempts):
            try: return self.transport(method, payload)
            except self._owner_api.HTTPFailure as e:
                if method == 'editMessageText' and e.not_modified:
                    self.audit('edit-already-current'); return True
                transient = e.status == 429 or 500 <= e.status <= 599
                self.audit('http-failure', method=method, status=e.status)
                if not transient or attempt == attempts-1: raise self._owner_api.Refused('Telegram HTTP request refused') from None
                delay = e.retry_after if type(e.retry_after) in (int, float) and e.retry_after > 0 else 2**attempt
                # Respect retry_after without one uninterruptible long sleep.
                while delay > 0:
                    chunk = min(30, delay); self.sleep(chunk); delay -= chunk
            except Exception:
                self.audit('transport-failure', method=method)
                raise self._owner_api.Refused('Telegram transport outcome unknown') from None
