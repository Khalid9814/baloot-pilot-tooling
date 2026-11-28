"""Locked owner delivery rereads refuse concurrent worker completions."""
import json
import unittest
from unittest.mock import patch

import owner_telegram as telegram
from sup.tests import test_owner_telegram as telegram_fixture


class DeliveryFreshReadTests(unittest.TestCase):
    def test_finish_refuses_fresh_locked_worker_recording_and_answered_rows(self):
        for stored_status in ('worker-recording', 'answered'):
            with self.subTest(status=stored_status):
                test_case = telegram_fixture.Telegram()
                test_case.setUp()
                self.addCleanup(test_case.doCleanups)
                bridge = test_case.bridge
                request = test_case.request()
                data = bridge.load()
                question = data['questions'][request['id']]
                question.update(pending={
                    'raw': '{}', 'update_id': 8, 'callback_id': 'cb', 'answer': 'yes'},
                    status='recording')
                bridge.save(data)
                disk = json.loads((bridge.state / 'owner-telegram-state.json').read_text())
                disk['questions'][request['id']]['status'] = stored_status
                (bridge.state / 'owner-telegram-state.json').write_text(json.dumps(disk))
                with patch.object(bridge, 'acknowledge') as acknowledge, \
                        patch.object(bridge, 'archive') as archive, \
                        patch.object(telegram, 'record') as record:
                    with self.assertRaisesRegex(
                            telegram.Refused,
                            '^owner question already answered or recording$'):
                        bridge.finish(data, question)
                acknowledge.assert_not_called()
                archive.assert_not_called()
                record.assert_not_called()


if __name__ == '__main__':
    unittest.main()
