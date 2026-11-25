"""Small shared helpers for P0-44 owner evidence transport tests."""
import base64
import json


def set_telegram_only(chain_module,chain_path,state,cutover_count):
    rows=chain_module.decode(chain_path.read_text(encoding='utf-8'))
    cutover=rows[cutover_count-1]
    (state/'owner-approval-mode').write_text('telegram-only\n')
    (state/'owner-approval-cutover.json').write_text(json.dumps({
        'rows':cutover_count,'head':cutover[3]}))


def append_manual_owner_row(chain_module,evidence):
    ledger=evidence['ledger']
    ledger.write_text(ledger.read_text(encoding='utf-8')+
        '- 2026-11-25T00:01:00Z OWNER chat P044-MANUAL-TEST Question: '
        '«Should this synthetic manual row be accepted?» Answer verbatim: «Yes»\n',
        encoding='utf-8')
    rows=chain_module.inventory(ledger.read_text(encoding='utf-8'),
        chain_module.seed_plan(evidence['chain'].read_text(encoding='utf-8')))
    evidence['chain'].write_text(chain_module.encode(rows),encoding='utf-8')
    return rows


def assert_owner_matches_fixture(testcase,record,evidence):
    owner=record['owner_evidence']
    testcase.assertEqual(base64.b64decode(owner['ledger_b64']),evidence['ledger'].read_bytes())
    testcase.assertEqual(base64.b64decode(owner['chain_b64']),evidence['chain'].read_bytes())
    testcase.assertEqual(base64.b64decode(owner['checkpoint_b64']),evidence['checkpoint'].read_bytes())
    testcase.assertEqual(base64.b64decode(owner['telegram_receipts'][evidence['update_id']]),
                         evidence['archive'])
