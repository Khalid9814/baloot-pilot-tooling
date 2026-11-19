"""Bridge: consumption methods; dependencies resolve through the public entry."""


class ConsumptionMethods:
    def complete(self, data, q):
        self.park_release(data, q)
        if not q.get('checkpoint_recorded'):
            try: self.echo_checkpoint(data, q)
            except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError) as error:
                self.failure('checkpoint-failed', q, str(error))
                return  # remains pending; no grant or release before completed echo
        if self.consumption_pending(q):
            q.pop('application', None)  # intent facts, not a partial outbox write, own recovery
            q['completion_pending'] = True
        if self.reconciliation_pending(q):
            try:
                with self._owner_api.locked(self.state/'.claimlock.mutex'):
                    reconciled = self.reconcile_release(data, q, (self._owner_api.continue_grant(q['question']) or self._owner_api.pr_scope(q['question']))['pr'])
            except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError):
                reconciled = False
            if reconciled: return
            if not (q.get('completion_pending') or self.deferred_release(q) or self.exhausted_notice_pending(q)):
                return
        if q['pending'].get('kind') == 'text':
            q['application'] = 'recorded-only'
        elif self.deferred_release(q):
            fields = self._owner_api.continue_grant(q['question']) or self._owner_api.pr_scope(q['question'])
            try:
                self.release(data, q, fields['pr'], 'continue' if self._owner_api.continue_grant(q['question']) else 'scope')
                q['application_message'] = self._owner_api.result_message(q)
            except self._owner_api.ReleaseDeferred as error:
                self.release_deferred(q, error)
            except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError) as error:
                q.update(application='failed', application_message=f'تم استلام الاعتماد لكن تعذّر تطبيقه: {error}')
                self.failure('application-failed', q, str(error))
        elif q.get('application') is None:
            if q['pending']['answer'] == 'لا':
                q.update(application='refused', application_message='تم استلام الرفض؛ لم يُطبّق أي تغيير.')
            else:
                for recognize, method in self._owner_api.APPLIERS:
                    fields = recognize(q['question'])
                    if fields is not None:
                        try:
                            getattr(self, method)(data, q, fields)
                            q['application_message'] = self._owner_api.result_message(q)
                        except self._owner_api.ConsumptionPending as error:
                            q.pop('application', None)
                            q['completion_pending'] = True
                            self.save(data)
                            self.failure('consumption-pending', q, str(error))
                            return
                        except self._owner_api.ReleaseDeferred as error:
                            self.release_deferred(q, error)
                        except (OSError, ValueError, KeyError, TypeError, self._owner_api.subprocess.SubprocessError) as error:
                            q.update(application='failed', application_message=f'تم استلام الاعتماد لكن تعذّر تطبيقه: {error}')
                            self.failure('application-failed', q, str(error))
                        break
                else: q['application'] = 'recorded-only'
        elif q['application'] == 'releasing':
            reason = 'release interrupted; operator reconciliation required (automatic replay refused)'
            q.update(application='failed', application_message='تم استلام الاعتماد لكن تعذّر تأكيد تطبيقه: '+reason)
            self.failure('application-failed', q, reason)
        self.park_release(data, q)
        q['completion_pending'] = self.deferred_release(q)
        exhausted_notice = self.exhausted_notice_pending(q)
        if exhausted_notice and not q['completion_pending']:
            pr = (self._owner_api.continue_grant(q['question']) or self._owner_api.pr_scope(q['question']))['pr']
            reason = self.deferred_reason(q)
            q.update(release_error=reason, release_exhausted_notice=True)
            q['application_message'] = (f"PR #{pr} — ledger line {q['receipt']['line']}: "
                f'تم حفظ الاعتماد؛ بقي التحرير مؤجلاً بعد ثلاث محاولات والتصعيد مفتوح. السبب: {reason}')
            self.audit('release-exhausted', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                       generation=q.get('release_generation'), reason=reason)
        q['result_notification_pending'] = (q.get('result_notification_pending', False) or
            ('application_message' in q and not q['completion_pending']
             and (q.get('application') != 'release-deferred' or exhausted_notice)))
        q['notification_pending'] = (q.get('notification_pending', False) or
            q.get('application') != 'release-deferred' or exhausted_notice)
        self.save(data)

    def notify_result(self, data, q):
        if q.get('result_notification_pending'):
            try:
                self.call('sendMessage', dict(chat_id=q['chat_id'], text=self._owner_api.result_message(q)))
                q['result_notification_pending'] = False; self.save(data)
                self.audit('result-notified', line=q['receipt']['line'], update_id=q['pending']['update_id'],
                           application=q.get('application'), generation=q.get('release_generation'))
            except self._owner_api.Refused:
                self.audit('notification-failed', method='sendMessage', update_id=q['pending']['update_id'])

    def notify(self, data, q):
        from owner_telegram_parts import correction
        pending = q['pending']
        if q.get('text_ack_pending'):
            try:
                self.call('sendMessage', dict(chat_id=q['chat_id'], text='تم تسجيل جوابك.'))
                q['text_ack_pending'] = False; self.save(data)
            except self._owner_api.Refused:
                self.audit('notification-failed', method='sendMessage', update_id=pending['update_id'])
        answer = 'تم تسجيل جوابك.' if pending.get('kind') == 'text' else f"سُجّل: {pending['answer']}"
        text = f"{q['question']}\n\n{answer}\nسطر السجل {q['receipt']['line']}"
        if q.get('application_message'): text += '\n'+self._owner_api.result_message(q)
        offer_correction = (not q.get('correction_used') and correction.unusable(self, q))
        if offer_correction:
            if correction.INSTRUCTION_SHA256 != self._owner_api.hashlib.sha256(correction.INSTRUCTION.encode()).hexdigest():
                raise self._owner_api.Refused('correction-instruction')
            text += '\n\n'+correction.INSTRUCTION
        self.notify_result(data, q)
        # The ledger is already durable. Notification failure never rolls it back.
        failed = False
        # Ack failure used to retry the already successful edit forever, yielding
        # Telegram's 400 "message is not modified". Track the edit independently.
        text_hash = self._owner_api.hashlib.sha256(text.encode()).hexdigest()
        if q.get('notified_text_sha256') != text_hash:
            # Keep even a long application diagnostic inside Telegram's limit.
            text = text.encode('utf-16-le')[:8192].decode('utf-16-le', errors='ignore')
            try:
                self.call('editMessageText', dict(chat_id=q['chat_id'], message_id=q['message_id'], text=text,
                                                reply_markup=dict(inline_keyboard=[])))
                q['notified_text_sha256'] = text_hash
                if offer_correction and correction.INSTRUCTION in text:
                    q['correction_binding'] = correction.binding(self, q, text)
                elif q.get('correction_used'):
                    q.pop('correction_binding', None)
                self.save(data)
            except self._owner_api.Refused:
                failed = True; self.audit('notification-failed', method='editMessageText', update_id=pending['update_id'])
        q['notification_pending'] = failed or q.get('result_notification_pending', False) or q.get('text_ack_pending', False); self.save(data)

    def typed_reply(self, data, update):
        from owner_telegram_parts import correction
        message = update.get('message')
        if not isinstance(message, dict): raise self._owner_api.Refused('message-shape')
        reply = message.get('reply_to_message')
        if not isinstance(reply, dict): raise self._owner_api.Refused('not-a-reply')
        if (type(message['from']['id']) is not int or message['from']['id'] != self.chat or
            type(message['chat']['id']) is not int or message['chat']['id'] != self.chat or
            type(reply['chat']['id']) is not int or reply['chat']['id'] != self.chat):
            raise self._owner_api.Refused('owner-or-chat')
        mid = message['message_id']; reply_id = reply['message_id']
        if type(mid) is not int or mid <= 0: raise self._owner_api.Refused('message-id')
        if type(reply_id) is not int or reply_id <= 0: raise self._owner_api.Refused('reply-message-id')
        if mid <= reply_id: raise self._owner_api.Refused('message-before-question')
        if mid in data.get('typed_message_ids', []): raise self._owner_api.Refused('message-replay')
        matches = [q for q in data['questions'].values()
                   if q.get('message_id') == reply_id and q['chat_id'] == self.chat]
        if len(matches) != 1: raise self._owner_api.Refused('reply-question')
        q = matches[0]
        if q['status'] == 'answered':
            if (correction.accepts(self, q, reply, reply.get('text')) and
                    self._owner_api.hashlib.sha256(q['question'].encode()).hexdigest() == q['question_sha256']):
                answer = self._owner_api.text_answer(q['key'], q['question'], message['text'])
                q['correction_used'] = True
                q['correction_text_sha256'] = q['correction_binding']['correction_text_sha256']
                self.save(data)
                return q, dict(callback_id='', kind='text', message_id=mid, answer=answer)
            raise self._owner_api.Refused('already-answered')
        if q['status'] != 'sent': raise self._owner_api.Refused('question-not-sent')
        if (self._owner_api.hashlib.sha256(q['question'].encode()).hexdigest() != q['question_sha256'] or
            not self._owner_api.question_message_matches(q['question'], reply.get('text'))):
            raise self._owner_api.Refused('question-bytes')
        answer = self._owner_api.text_answer(q['key'], q['question'], message['text'])
        return q, dict(callback_id='', kind='text', message_id=mid, answer=answer)

    def notify_typed_refusal(self, update, reason):
        message = update.get('message', {})
        if not isinstance(message, dict): return
        sender, chat = message.get('from'), message.get('chat')
        if (not isinstance(sender, dict) or not isinstance(chat, dict) or
                type(sender.get('id')) is not int or sender['id'] != self.chat or
                type(chat.get('id')) is not int or chat['id'] != self.chat): return
        text = {
            'not-a-reply': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي الذي لم تُجب عنه، ثم أعد إرسال جوابك في سطر واحد.',
            'reply-question': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي المرسلة من البوت، ثم أعد إرسال جوابك.',
            'question-bytes': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي، ثم أعد إرسال جوابك.',
            'already-answered': 'لم يُسجّل جواب جديد؛ هذا السؤال أُجيب عنه بالفعل.',
            'question-not-sent': 'لم يُسجّل جوابك؛ لم يكتمل إرسال هذا السؤال، ويلزم فحص المشرف.',
            'reply-message-id': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي نفسها، ثم أعد إرسال جوابك.',
            'message-before-question': 'لم يُسجّل جوابك؛ رسالتك أقدم من السؤال. استخدم «رد» على السؤال الأصلي وأرسل جوابًا جديدًا.',
            'message-replay': 'لم يُسجّل جواب جديد؛ هذه الرسالة سُجّلت من قبل.',
            'owner fields must be nonempty without guillemets/control characters': 'لم يُسجّل جوابك؛ لا تستخدم علامتي « » أو رموز التحكم، ولا ترسل جوابًا فارغًا. أعد إرساله باستخدام «رد» على السؤال الأصلي.',
            'owner header must be a single line and continuations cannot introduce ledger entries': 'لم يُسجّل جوابك؛ أعد إرساله في سطر واحد دون أسطر إضافية، باستخدام «رد» على السؤال الأصلي.',
            'reserved owner header token': 'لم يُسجّل جوابك؛ يحتوي كلمة محجوزة للنظام. أعد صياغته ثم أرسله باستخدام «رد» على السؤال الأصلي.',
            'typed authority/choice answer refused': 'لم يُسجّل اعتماد نصّي؛ استخدم أزرار القرار الموجودة على رسالة السؤال.',
            'typed conversational answer refused': 'لم يُسجّل ردّ إقرار أو مجاملة؛ استخدم زر القرار للسؤال الذي يطلب قرارًا، أو أرسل جوابًا موضوعيًا للسؤال النصّي.',
            'Telegram owner fields must be single lines': 'لم يُسجّل جوابك؛ أعد إرساله في سطر واحد باستخدام «رد» على السؤال الأصلي.',
            'typed answer too long': 'لم يُسجّل جوابك؛ اختصره إلى ٢٠٠٠ وحدة نصية ثم أعد إرساله باستخدام «رد» على السؤال الأصلي.',
        }.get(reason)
        if text:
            try: self.call('sendMessage', dict(chat_id=self.chat, text=text))
            except self._owner_api.Refused: self.audit('notification-failed', method='sendMessage', update_id=update['update_id'])
