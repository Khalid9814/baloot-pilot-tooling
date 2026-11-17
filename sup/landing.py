#!/usr/bin/env python3
"""Freeze, qualify, and atomically activate a dependency-complete generation.

Only the supervisor invokes activation. Dry-run never updates refs or live paths.
A crash between ref CAS and activation fails closed; re-running reconciles it.
"""
import argparse
import ast
import configparser
import ctypes
import fcntl
import hashlib
import importlib.util
import json
import os
import pwd
import re
from pathlib import Path
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
import time

# Qualification may import sibling modules, but must never dirty its candidate.
sys.dont_write_bytecode = True

SCHEMA = 1
COMPANION_DIRS = ('devtools', 'sknana-tools', 'conductor', 'localci')
# Conductor owns mutable adjacent state; it is snapshotted for imports only.
ALIAS_DIRS = ('devtools', 'sknana-tools', 'localci')
# Preserve these inodes in bootstrap-companions; never archive or move a lock.
# The launcher binds their writable custody over qualified empty placeholders.
COMPANION_RUNTIME = {'localci/.locks': 'directory',
                     'sknana-tools/.cmdlink.sh.safe-edit.lock': 'file'}
COMPANION_OUTPUT_DIRS = ('localci-reports','autoreview','packet-records')
ARCHIVE_TREES = ('devtools/fix-gate-dart-selector-evidence-20261102T095421192160Z',
                 'conductor/evidence')

SERVICE_ENTRIES = ('baloot.sh','prep.sh','baloot-autoreview.sh','governor.py','watchdog.sh',
                   'sup/ci-feedback.sh','sup/main-baseline.sh','sup/owner_telegram.py')
# A user-manager transient job starts outside its submitter's mount namespace.
# It must attest and rebuild runtime custody just like the eight base units.
HELPER_ENTRIES = ('clean-runs.sh','tracker-merge.sh','sup/wake-supervisor.sh',
                  'sup/request-delivery.py','sup/owner-ask.py','sup/github-ask.sh',
                  'sup/plan-reminders.py','sup/sync_dispatch.py','sup/add-lesson.sh','sup/unhold.sh')
ENTRIES = SERVICE_ENTRIES + HELPER_ENTRIES
FENCED_UNITS = ('baloot-autopilot-main','baloot-autopilot-prep@','baloot-autoreview',
                'baloot-governor','baloot-watchdog','baloot-ci-feedback',
                'baloot-main-baseline','baloot-owner-telegram')
# A conservative launch contract, not a general systemd interpreter. Adding a
# directive requires reviewing its effect on bwrap's user/mount capability needs.
# In particular user-manager filesystem sandboxing implicitly enters PrivateUsers;
# RestrictNamespaces/SystemCallFilter can directly deny the launcher's syscalls.
LAUNCH_PROPERTIES = frozenset('''Type ExecStart TimeoutStartSec Environment Nice
CPUWeight IOWeight IOSchedulingClass IOSchedulingPriority KillMode Restart RestartSec
WorkingDirectory UMask NoNewPrivileges StandardOutput StandardError'''.split())
from code_generation import RUNTIME_FILES, RUNTIME_DIRS, pilot_runtime_member
REQUIRED = ('gate.py','overlapcheck.py','gate_slot_run.py','gate_slots.py',
            'gate_flutter_outputs.py','gate_speed.py','gate_failures.py','gate_run_manifest.py',
            'gate_test_inputs.py','gate_workflow_inputs.py','common.py')
E2E_SEAMS = frozenset('''fixture-and-egress plan-slice-plan-next plan-remedy agreement-inputs
debate-two-round-adopt assent-finalization replay-verification dry-run-receipt legacy-queue-scope
queue-receipt plan-admission-handoff two-host-sync phase-a-admission writer-round-verdict
writer-frozen-admission local-gate guarded-push-publication pr-creation-prep-evidence
independent-review ci-judge-large-object-checks transport-consumer-negatives slot-required-objects
merge-record merge-slot-publication postmerge-close-next-slice owner-question-tap-apply-release'''.split())


def isolated_host_inputs():
    """Derive production isolation inputs; never trust caller PILOT_* paths.

    Match cmdlink-worker's account binding. A nested wrapper supplies the
    original host through /run; test-isolated authenticates that read-only
    context, its token, inodes and config mask before executing candidate code.
    """
    context=Path('/run/pilot-test-isolation.json')
    if context.exists():
        home=Path(json.loads(context.read_text())['host']['path'])
    else:
        home=Path(pwd.getpwuid(os.getuid()).pw_dir).resolve(strict=True)
        if home == Path('/') or Path.home().resolve(strict=True) != home:
            raise ValueError('production landing HOME must be the invoking account home')
    config=home/'.config'
    if config.is_symlink() or not config.is_dir():
        raise ValueError('production landing requires physical invoking home .config')
    cli=Path.home()/'.npm-global/lib/node_modules/@openai/codex'
    cli=cli.resolve(strict=True)
    if not cli.is_dir():raise ValueError('production landing requires installed Codex directory')
    return dict(PILOT_CODEX_INSTALL=str(cli),PILOT_TEST_HOST_HOME=str(home),
                PILOT_TEST_HOST_CONFIG=str(config))


from landing_parts.context import qualification_context
from landing_parts import inventory as _landing_inventory
from landing_parts import assembly as _landing_assembly
from landing_parts import qualification as _landing_qualification
from landing_parts import custody as _landing_custody
from landing_parts import bootstrap as _landing_bootstrap
from landing_parts import references as _landing_references
from landing_parts import activation as _landing_activation


def digest(raw):
    return _landing_inventory.digest(globals(), raw)


def encoded(row):
    return _landing_inventory.encoded(globals(), row)


def run(args, **kwargs):
    return _landing_inventory.run(globals(), args, **kwargs)


def git(tree, *args):
    return _landing_inventory.git(globals(), tree, *args)


def inventory(root):
    'Every regular generation member, with modes; runtime is never packaged.'
    return _landing_inventory.inventory(globals(), root)


def companion_members(tools):
    'The copy contract, pruning archives before even listing their contents.'
    return _landing_inventory.companion_members(globals(), tools)


def companion_inventory(tools):
    return _landing_inventory.companion_inventory(globals(), tools)


def import_companions(tools, target, adjudication, candidates):
    'Reproducible byte-only export; screen the export before repository import.\n\n    Removed archive hashes come from the sealed receipt, never archive contents.\n    '
    return _landing_inventory.import_companions(globals(), tools, target, adjudication, candidates)


def checked_companion(tree):
    'Validate the entire candidate tree, including unclassified extra members.'
    return _landing_inventory.checked_companion(globals(), tree)


def check_companion_transition(tree, active):
    'First landing accepts only the exact, reviewed evidence-only removal.'
    return _landing_inventory.check_companion_transition(globals(), tree, active)


COMPANION_OVERRIDES = {'sup/cmdlink-worker.sh':'sknana-tools/cmdlink.sh',
                       'sup/tests/companion_gate_speed.py':'devtools/gate_speed.py'}


def companion_override_bytes(path):
    if path.name=='cmdlink-worker.sh':
        from cmdlink.source import read_cmdlink
        return read_cmdlink(path).encode()
    return path.read_bytes()


def assemble_candidate(tree, dest):
    'Landing assembly has exactly one source, with no tools-root fallback.'
    return _landing_assembly.assemble_candidate(globals(), tree, dest)


def copy_candidate(tree, tools, dest):
    'Keep the explicit copier seam used by packaging and landing fixtures.\n\n    Landing always passes tree/companion, selecting the validated assembler.\n    Other explicit sources remain available for legacy packaging parity tests.\n    Neither path discovers or falls back to an installed tools root.\n    '
    return _landing_assembly.copy_candidate(globals(), tree, tools, dest)


def _copy_candidate(tree, tools, dest):
    return _landing_assembly._copy_candidate(globals(), tree, tools, dest)


def seal_candidate_identity(root,commit):
    # Evidence producers must not rediscover an installed Git checkout while
    # running from a frozen artifact. Use the same identity as the wire packer,
    # including the read-only modes that activation will install.
    return _landing_assembly.seal_candidate_identity(globals(), root, commit)


# All current non-unit CLI entrypoints are reviewed in this inventory. New
# scripts must declare their custody before E2E/qualification can accept them.
ENTRY_FENCE_EXCEPTIONS = frozenset(('sup/landing.py','sup/run-landed.py','sup/landed_entry.py',
    'sup/land.sh','sup/check-landed.sh','sup/test-isolated.sh','sup/selftest.sh',
    'sup/enforcement-selftest.sh','sup/test-network-filter.py','sup/cmdlink-worker.sh'))

def check_runtime_entries(pilot):
    return _landing_assembly.check_runtime_entries(globals(), pilot)


def check_companions(root, evidence=None):
    return _landing_assembly.check_companions(globals(), root, evidence)


def expected_policy(tree, base):
    return _landing_qualification.expected_policy(globals(), tree, base)


# Immutable reviewed historical ceiling. Removing a candidate exception must not
# retroactively invalidate the still-active generation's qualification receipt.
BOOTSTRAP_EXPECTED = {
    'legacy-queue-scope':'A6-01',
    'queue-receipt':'A6-02',
    'slot-required-objects':'A5-01',
    'writer-frozen-admission':'A6-03',
}


def checked_policy(policy):
    return _landing_qualification.checked_policy(globals(), policy)


def qualify(root, evidence, policy, active=None, *, source_root, trusted_base):
    return _landing_qualification.qualify(globals(), root, evidence, policy, active, source_root=source_root, trusted_base=trusted_base)


def validate_report(report,policy):
    return _landing_qualification.validate_report(globals(), report, policy)


def verify_active(deployment, tooling, live=None, allow_pending=False,check_aliases=True,allow_sync=False):
    return _landing_custody.verify_active(globals(), deployment, tooling, live, allow_pending, check_aliases, allow_sync)


def queue_sync(queue,identity):
    return _landing_custody.queue_sync(globals(), queue, identity)


def mutable_member(path):
    return _landing_custody.mutable_member(globals(), path)


def issue(kind,path,why,remedy):
    return _landing_custody.issue(globals(), kind, path, why, remedy)


class Prerequisites(ValueError):
    def __init__(self,rows):
        self.rows=[dict({'class':r['class_']},**{k:v for k,v in r.items() if k!='class_'}) for r in rows]
        super().__init__('bootstrap prerequisites: '+json.dumps(self.rows,sort_keys=True))


def companion_class(relative):
    'Code is the default, including dot directories and node_modules.\n\n    Only reviewed historical evidence, backups, and derived bytecode are archives.\n    Unknown mutable members refuse rather than being silently dropped.\n    '
    return _landing_custody.companion_class(globals(), relative)


def walk_members(root,errors):
    'Unlike rglob, surface unreadable subdirectories as inventory failures.'
    return _landing_custody.walk_members(globals(), root, errors)


def held_lock_inodes():
    # Read-only kernel inventory covers flock, POSIX and OFD locks without
    # acquiring/releasing tools' locks or opening mutable files for writing.
    return _landing_custody.held_lock_inodes(globals())


def companion_prerequisites(tools):
    return _landing_custody.companion_prerequisites(globals(), tools)


def verify_companion_aliases(tools):
    return _landing_custody.verify_companion_aliases(globals(), tools)


def archive_inventory(path):
    return _landing_custody.archive_inventory(globals(), path)


def prepare_bootstrap(tools,apply=False):
    'No writes by default. Same-filesystem rename with durable resumable intent.\n\n    Runtime members are excluded, even when held. No unlink/copy/delete fallback.\n    '
    return _landing_bootstrap.prepare_bootstrap(globals(), tools, apply)


def runtime_names(previous):
    return _landing_bootstrap.runtime_names(globals(), previous)


def verify_runtime_device(previous,deployment):
    return _landing_bootstrap.verify_runtime_device(globals(), previous, deployment)


def fenced_command(command):
    return _landing_references.fenced_command(globals(), command)


def service_properties(text):
    'Read the reviewed INI subset with the stdlib; retain repeated sections.\n\n    Repeated keys within a section and systemd-only escape syntaxes refuse:\n    unsupported syntax must never silently lose a hardening property in smoke.\n    '
    return _landing_references.service_properties(globals(), text)


def check_unit_launchers(units):
    return _landing_references.check_unit_launchers(globals(), units)


def references_tree(text):
    return _landing_references.references_tree(globals(), text)


def reference_prerequisites(services,cron_root,user_crontab):
    return _landing_references.reference_prerequisites(globals(), services, cron_root, user_crontab)


def verify_references(services,cron_root,user_crontab):
    return _landing_references.verify_references(globals(), services, cron_root, user_crontab)


def bootstrap_prerequisites(tree,live,base,deployment,services,companions,cron_root,user_crontab=None):
    return _landing_references.bootstrap_prerequisites(globals(), tree, live, base, deployment, services, companions, cron_root, user_crontab)


def verify_bootstrap(*args,**kwargs):
    return _landing_references.verify_bootstrap(globals(), *args, **kwargs)


def relocate(source,target):
    # Linux no-replace rename: a concurrent destination can never be overwritten.
    return _landing_activation.relocate(globals(), source, target)


def exchange(left,right):
    return _landing_activation.exchange(globals(), left, right)


def finish_bootstrap(deployment,live,companion_aliases=None):
    return _landing_activation.finish_bootstrap(globals(), deployment, live, companion_aliases)


def activate(root, receipt, deployment, tree, base, head, evidence=None, sync_queue=None,bootstrap_live=None,companion_aliases=None,require_sync=False,superseded_sync=None):
    return _landing_activation.activate(globals(), root, receipt, deployment, tree, base, head, evidence, sync_queue, bootstrap_live, companion_aliases, require_sync, superseded_sync)


def recover_pending(deployment,tree,head,live):
    return _landing_activation.recover_pending(globals(), deployment, tree, head, live)


def wait_sync(deployment,identity,queue,timeout=240):
    'Success requires delivered worker output AND its fenced runtime receipt.'
    return _landing_activation.wait_sync(globals(), deployment, identity, queue, timeout)


def save(path,row):
    return _landing_activation.save(globals(), path, row)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('worktree',type=Path)
    p.add_argument('--prepare-bootstrap',action='store_true',help='review retained relocation plan; no changes unless --apply')
    p.add_argument('--apply',action='store_true',help='supervisor-only application of --prepare-bootstrap')
    p.add_argument('--dry-run',action='store_true')
    p.add_argument('--tools-root',type=Path,default=os.environ.get('PILOT_TEST_TOOLS_ROOT'))
    p.add_argument('--import-companions',type=Path,metavar='TARGET',help='export classified source for screening; target must not exist')
    p.add_argument('--adjudication',type=Path,help='supervisor screening adjudication (import only)')
    p.add_argument('--screen-candidates',type=Path,help='exact adjudicated location-only rows (import only)')
    p.add_argument('--deployment',type=Path,default=Path('/home/khalid/work/ap3-landed'))
    p.add_argument('--live',type=Path,default=Path('/home/khalid/work/baloot-autopilot3'))
    p.add_argument('--sync-queue',type=Path,default=Path('/home/khalid/work/codex-tasks/sknana-cmd'))
    p.add_argument('--supersede-sync',metavar='GENERATION',help='supervisor-only: replace this failed sync with a fully qualified newer landing; keep pilot fenced')
    p.add_argument('--retry-sync',action='store_true',help='requeue a failed landing sync; retain previous output in sync-queue')
    p.add_argument('--sync-timeout',type=float,default=240,help='seconds to await matching worker output and runtime receipt')
    p.add_argument('--bootstrap',action='store_true',help='first supervisor installation; requires clean live bytes and fenced service units')
    p.add_argument('--services-root',type=Path,default=Path('/home/khalid/.config/systemd/user'))
    p.add_argument('--cron-root',type=Path,default=Path('/etc'),help='cron inventory root; scans files named crontab and cron.* directories')
    p.add_argument('--user-crontab',type=Path,help='supervisor-exported complete user crontab (empty file if none)')
    p.add_argument('--companion-live-root',type=Path,default=Path('/home/khalid/work/codex-tasks'))
    p.add_argument('--evidence',type=Path)
    p.add_argument('--check-live',action='store_true')
    a=p.parse_args(argv)
    superseded_sync=None
    evidence=a.evidence or Path(tempfile.mkdtemp(prefix='pilot-landing-evidence-'))
    try:
        evidence.mkdir(parents=True,exist_ok=True)
        save(evidence/'landing-status.json',dict(status='running',phase='preflight'))
        if a.supersede_sync and (a.retry_sync or a.bootstrap or a.prepare_bootstrap or a.check_live):
            raise ValueError('--supersede-sync requires a normal newer landing')
        tree=a.worktree.resolve(strict=True)
        if a.import_companions:
            if not all((a.tools_root,a.adjudication,a.screen_candidates)):
                raise ValueError('import requires --tools-root, --adjudication and --screen-candidates')
            manifest=import_companions(a.tools_root,a.import_companions,a.adjudication,a.screen_candidates)
            save(evidence/'landing-status.json',dict(status='exported-for-screening',files=len(manifest['files']),source_generation=manifest['source_generation']))
            return 0
        base=git(tree,'rev-parse','refs/heads/tooling')
        if a.check_live:
            print('PASS landed generation '+str(verify_active(a.deployment,base,a.live)));return 0
        if a.apply and not a.prepare_bootstrap:raise ValueError('--apply requires --prepare-bootstrap')
        if a.prepare_bootstrap:
            if a.bootstrap or a.check_live:raise ValueError('--prepare-bootstrap is a separate migration operation')
            if a.apply and a.dry_run:raise ValueError('--apply and --dry-run are mutually exclusive')
            print(json.dumps(prepare_bootstrap(a.tools_root or a.companion_live_root,a.apply),sort_keys=True,indent=2))
            return 0
        if a.bootstrap:
            rows=bootstrap_prerequisites(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
            dirty=git(tree,'status','--porcelain','--untracked-files=all','--ignored')
            if dirty:rows.append(issue('candidate-dirty',tree,'candidate worktree is dirty; supervisor must commit intended range',
                                      'Review and commit the intended candidate changes after qualification; rerun bootstrap dry-run on that clean commit.'))
            if (a.deployment/'pending.json').exists():rows.append(issue('pending-transaction',a.deployment/'pending.json','interrupted landing transaction','Supervisor reconciles the reviewed journal before a fresh bootstrap; dry-run cannot change it.'))
            try:git(tree,'merge-base','--is-ancestor',base,git(tree,'rev-parse','HEAD'))
            except ValueError:rows.append(issue('candidate-history',tree,'candidate is not a fast-forward of tooling','Rebase the reviewed candidate on tooling and rerun both gates.'))
            try:checked_companion(tree)
            except (OSError,ValueError,KeyError) as error:
                rows.append(issue('qualification-tools',tree/'companion',str(error),'Supply the reviewed candidate companion tree and manifest.'))
            if rows:
                if a.evidence:
                    a.evidence.mkdir(parents=True,exist_ok=True)
                    save(a.evidence/'bootstrap-prerequisites.json',dict(schema=1,prerequisites=[dict({'class':r['class_']},**{k:v for k,v in r.items() if k!='class_'}) for r in rows]))
                raise Prerequisites(rows)
        # No ignored/untracked code may be tested but omitted from a commit.
        dirty=git(tree,'status','--porcelain','--untracked-files=all','--ignored')
        if dirty:raise ValueError('candidate worktree is dirty; supervisor must commit intended range: '+dirty[:1500])
        head=git(tree,'rev-parse','HEAD')
        if (a.deployment/'pending.json').exists():
            if a.dry_run:raise ValueError('interrupted landing transaction; dry-run cannot reconcile it')
            common=Path(git(tree,'rev-parse','--path-format=absolute','--git-common-dir'))
            recover_fd=os.open(common,os.O_RDONLY)
            try:
                fcntl.flock(recover_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if recover_pending(a.deployment,tree,head,a.live):
                    if (a.deployment/'sync-required.json').exists():
                        row=json.loads((a.deployment/'sync-required.json').read_text())
                        wait_sync(a.deployment,row['generation'],a.sync_queue,a.sync_timeout)
                    print('RECOVERED verified landing '+head);return 0
            finally:os.close(recover_fd)
        if (a.deployment/'sync-required.json').exists():
            requirement=json.loads((a.deployment/'sync-required.json').read_text())
            if a.supersede_sync:
                if requirement['generation']!=a.supersede_sync or requirement['commit']!=base or head==base:
                    raise ValueError('supersede requires the exact outstanding generation and a newer candidate based on active tooling')
                active=verify_active(a.deployment,base,a.live,allow_sync=True)
                if active.name!=requirement['generation']:raise ValueError('outstanding sync differs from active generation')
                superseded_sync=requirement
            else:
                if a.dry_run:raise ValueError('CRIT outstanding landing sync; dry-run cannot reconcile it')
                if requirement['commit']!=head:raise ValueError('CRIT retry original landed commit or use supervisor --supersede-sync GENERATION')
                verify_active(a.deployment,head,a.live,allow_sync=True)
                identity=requirement['generation']
                if a.retry_sync:
                    output=a.sync_queue/('ap3-land-'+identity+'.out')
                    if output.exists():
                        retained=a.deployment/'sync-queue'/(identity+'-retry-'+str(time.time_ns())+'.out')
                        shutil.copy2(output,retained);output.unlink()
                    requirement['queued_at']=time.time();save(a.deployment/'sync-required.json',requirement)
                    queue_sync(a.sync_queue,identity)
                wait_sync(a.deployment,identity,a.sync_queue,a.sync_timeout)
                print('LANDED '+identity+'; ap3-sync verified');return 0
        elif a.supersede_sync:raise ValueError('no outstanding sync to supersede')
        git(tree,'merge-base','--is-ancestor',base,head)
        if a.tools_root is not None and a.tools_root.resolve()!=(tree/'companion').resolve():
            print('--tools-root is ignored for landing; candidate companion/ is required',file=sys.stderr)
        active=None
        if a.bootstrap:
            verify_bootstrap(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
            if companion_inventory(a.companion_live_root)!=checked_companion(tree)['files']:
                raise ValueError('bootstrap companion bytes differ from candidate manifest')
        else:
            active=verify_active(a.deployment,base,a.live,allow_sync=superseded_sync is not None)
        policy=expected_policy(tree,base)
        # An exclusive lock on the common git directory serializes landers. It
        # requires no lock-file write in dry-run and does not need the pilot.
        common=Path(git(tree,'rev-parse','--path-format=absolute','--git-common-dir'))
        fd=os.open(common,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with tempfile.TemporaryDirectory(prefix='pilot-generation-') as tmp:
                root=Path(tmp)
                copy_candidate(tree,tree/'companion',root)
                original=inventory(root)
                save(evidence/'landing-status.json',dict(status='running',phase='qualification',candidate=str(root/'baloot-autopilot3'),commit=head,policy=policy))
                receipt=qualify(root,evidence,policy,active,source_root=tree,trusted_base=base)
                # Re-read candidate and companions: even an edit reverted before
                # testing ended cannot install bytes other than the frozen copy.
                with tempfile.TemporaryDirectory(prefix='pilot-recheck-') as again:
                    copy_candidate(tree,tree/'companion',Path(again))
                    if inventory(Path(again))!=original:raise ValueError('candidate or companions changed during qualification')
                if git(tree,'status','--porcelain','--untracked-files=all','--ignored'):raise ValueError('candidate became dirty during qualification')
                if git(tree,'rev-parse','HEAD')!=head or git(tree,'rev-parse','refs/heads/tooling')!=base:raise ValueError('candidate or tooling ref moved during qualification')
                if a.bootstrap:verify_bootstrap(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
                else:
                    if verify_active(a.deployment,base,a.live,allow_sync=superseded_sync is not None)!=active:
                        raise ValueError('active generation changed during qualification')
                if superseded_sync is not None and json.loads((a.deployment/'sync-required.json').read_text())!=superseded_sync:
                    raise ValueError('outstanding sync changed during qualification')
                if a.dry_run:
                    save(evidence/'dry-run.json',dict(receipt,commit=head,previous=base,activation=False))
                    print('ACCEPT dry-run: full selftest + E2E passed; complete generation '+receipt['manifest_sha256'])
                else:
                    names=(*ALIAS_DIRS,*(['heavy.sh'] if (root/'codex-tasks/heavy.sh').is_file() else []))
                    aliases={name:str(a.companion_live_root/name) for name in names} if a.bootstrap else None
                    identity=activate(root,receipt,a.deployment,tree,base,head,evidence,a.sync_queue,a.live if a.bootstrap else None,aliases,require_sync=True,superseded_sync=superseded_sync)
                    print('WAIT ap3-sync '+identity,flush=True)
                    wait_sync(a.deployment,identity,a.sync_queue,a.sync_timeout)
                    print('LANDED '+identity+'; ap3-sync verified')
        finally:os.close(fd)
        save(evidence/'landing-status.json',dict(json.loads((evidence/'landing-status.json').read_text()),status='accepted',phase='complete',dry_run=a.dry_run,commit=head))
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        prefix='CRIT landing sync unverified: ' if (a.deployment/'sync-required.json').exists() else 'REFUSE: '
        try:
            status=json.loads((evidence/'landing-status.json').read_text())
            save(evidence/'landing-status.json',dict(status,status='refused',reason=str(error)))
        except (OSError,ValueError):pass
        print(prefix+str(error)+'; evidence='+str(evidence),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
