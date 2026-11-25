"""Small shared helpers for P0-44 owner evidence transport tests."""
import base64
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

SUP = Path(__file__).resolve().parents[2]
FIXTURE = SUP / 'tests' / 'fixtures' / 'enforce5'
OWNER_CHAIN_FILE = SUP / 'owner-ledger-chain.py'
TEST_TELEGRAM_ID = 976543210


def _chain_module():
    spec = importlib.util.spec_from_file_location('p044_chain', OWNER_CHAIN_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prepare_owner_evidence(tasks,state,uid=900000001,receipt_count=1,archive_size=None):
    """Create valid ledger, chain, checkpoint, and matching receipt fixtures."""
    tasks = Path(tasks)
    state = Path(state)
    tasks.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    ledger_path = tasks / 'claude-ledger.md'
    chain_path = tasks / 'owner-answers.chain.tsv'
    shutil.copyfile(FIXTURE / ledger_path.name, ledger_path)
    shutil.copyfile(FIXTURE / chain_path.name, chain_path)
    chain_module = _chain_module()
    chain_text = chain_path.read_text(encoding='utf-8')
    sender_id = TEST_TELEGRAM_ID
    answer = 'Use the fixture result'
    markers=[]
    archives={}
    for number in range(receipt_count):
        receipt_id=uid+number
        message_id=71+number
        question=f'Should fixture receipt {number} travel with this owner answer?'
        archive=json.dumps({
            'update_id':receipt_id,
            'message':{
                'message_id':message_id+1,
                'chat':{'id':sender_id},
                'from':{'id':sender_id},
                'reply_to_message':{
                    'message_id':message_id,
                    'chat':{'id':sender_id},
                    'text':question,
                },
                'text':answer,
            },
        },ensure_ascii=False,separators=(',',':')).encode('utf-8')
        if archive_size is not None:
            archive+=b' ' * max(0,archive_size-len(archive))
        archives[str(receipt_id)]=archive
        markers.append(
            f'- 2026-11-25T00:00:00Z OWNER chat P044-FIXTURE-{number} '
            f'TELEGRAM update_id={receipt_id} message_id={message_id} from={sender_id} '
            f'raw_sha256={hashlib.sha256(archive).hexdigest()} '
            f'question_sha256={hashlib.sha256(question.encode()).hexdigest()} '
            f'Question: «{question}» Answer verbatim: «{answer}»\n'
        )
    ledger_path.write_text(ledger_path.read_text(encoding='utf-8') + ''.join(markers),
                           encoding='utf-8')
    rows = chain_module.inventory(ledger_path.read_text(encoding='utf-8'),
                                  chain_module.seed_plan(chain_text))
    chain_path.write_text(chain_module.encode(rows), encoding='utf-8')
    checkpoint = tasks / 'owner-answers.chain.tsv.checkpoint.json'
    checkpoint.write_text(json.dumps({
        'head': rows[-1][3],
        'echo_reference': 'offline P0-44 fixture echo',
        'recorded_at': '2026-11-25T00:00:00Z',
    }), encoding='utf-8')
    receipt_root = state / 'owner-telegram'
    receipt_root.mkdir(exist_ok=True)
    receipt_paths={}
    for receipt_id,archive in archives.items():
        path=receipt_root / f'{receipt_id}.json'
        path.write_bytes(archive)
        receipt_paths[receipt_id]=path
    return dict(ledger=ledger_path, chain=chain_path, checkpoint=checkpoint,
                receipt=receipt_paths[str(uid)],receipts=receipt_paths,
                update_id=str(uid),archive=archives[str(uid)],archives=archives)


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
