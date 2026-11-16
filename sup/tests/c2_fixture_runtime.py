"""Package real shared contracts for offline pilot fixtures; no authority stubs."""
import re,shutil,sys
from pathlib import Path
SUP=Path(__file__).resolve().parents[1]
DEPENDENCIES={'initial_publish': ('repair_create_pr', 'repair_creation_ready', 'initial_pr_disposition', 'task_effect', 'task_bind_locks'), 'initial_pr_disposition': ('claim_pr', 'claim_fence', 'repair_round_complete'), 'packet_reserve': ('task_lease', 'retry_envelope'), 'packet_admit': ('packet_observation', 'packet_control'), 'packet_observation': ('retry_envelope',), 'queue_publish': ('retry_envelope', 'packet_control'), 'task_release': ('task_lease',), 'capture_existing_exit': ('packet_control',), 'codex_run': ('repair_writer_reserve', 'repair_guidance_append', 'repair_writer_finished', 'task_effect'), 'repair_guidance_append': ('standing_guidance',), 'repair_writer_reserve': ('repair_rpc',), 'repair_round_complete': ('repair_rpc',), 'repair_rpc': ('lifecycle',), 'repair_checkpoint': ('repair_rpc', 'repair_checkpoint_project'), 'nochange_record_round': ('repair_checkpoint_project',), 'nochange_prelaunch': ('repair_checkpoint',)}
def prefix(name,source):
    result=[]
    for dep in DEPENDENCIES.get(name,()):
        m=re.search(r'^'+re.escape(dep)+r'\(\) \{.*?^\}',source,re.M|re.S)
        if m:result.append(prefix(dep,source)+m[0])
    return '\n'.join(result)+'\n' if result else ''
def install(directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    shutil.copytree(SUP/'task_close',directory/'task_close',dirs_exist_ok=True)
    shutil.copytree(SUP/'task_close',directory/'task_close',dirs_exist_ok=True)
    shutil.copytree(SUP/'repair_lifecycle',directory/'repair_lifecycle',dirs_exist_ok=True)
    shutil.copytree(SUP/'repair_projection',directory/'repair_projection',dirs_exist_ok=True)
    for name in ('nochange_preflight.py', 'task_custody.py', 'claim_identity.py', 'pr_lifecycle.py', 'packet_retry.py', 'plan_records.py', 'task_terminal.py', 'owner_continuation.py', 'continuation_record.py', 'state_generation.py', 'sync_result.py', 'code_generation.py', 'task-publish.py', 'resource_lifetime.py', 'reap.py', 'claim.sh', 'plan_locks.py', 'review_contract.py'):
        shutil.copyfile(SUP/name,directory/name)
def effective(path,state):
    if str(SUP) not in sys.path:sys.path.insert(0,str(SUP))
    from packet_retry import effective as resolve
    return resolve(state,Path(path).read_bytes()).decode()
