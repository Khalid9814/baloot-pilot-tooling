"""Disposable Git custody for tests that invoke the real size guard/selftest."""
import os
from pathlib import Path
import shutil
import subprocess


def policy_parent(root, source, *, real_tree=False):
    """Return an explicit policy-bearing parent; never change source Git state."""
    repository = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', source))
    objects = subprocess.check_output(
        ['git', '-C', str(repository), 'rev-parse', '--path-format=absolute',
         '--git-path', 'objects'], text=True).strip()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    (root/'.git/objects/info/alternates').write_text(objects + '\n')
    env = dict(os.environ, GIT_AUTHOR_NAME='size fixture',
               GIT_AUTHOR_EMAIL='fixture@example.invalid',
               GIT_COMMITTER_NAME='size fixture',
               GIT_COMMITTER_EMAIL='fixture@example.invalid')
    def git(*args, **kwargs):
        return subprocess.check_output(['git', '-C', str(root), *args], env=env, **kwargs)
    if real_tree:
        head = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'],
                                       text=True).strip()
        git('read-tree', head)
    else:
        checks = root/'sup/checks'
        checks.mkdir(parents=True, exist_ok=True)
        for name in ('size_guard.py','size_inventory.py','text_size_policy.py'):
            shutil.copyfile(source/'sup/checks'/name, checks/name)
        for name in ('code_generation.py','pr_lifecycle.py'):
            shutil.copyfile(source/'sup'/name,root/'sup'/name)
        (checks/'size-debt.json').write_text('[]\n')
        (checks/'other-text-debt.json').write_text('{"version":2,"byte_limit":262144,"exceptions":[]}\n')
        git('add', '-f', '.')
    tree = git('write-tree').decode().strip()
    parent = git('commit-tree', tree, input=b'disposable size policy fixture\n').decode().strip()
    return dict(TRUSTED_PR_BASE=parent, PILOT_SIZE_GIT_ROOT=str(root),
                PILOT_SIZE_BOOTSTRAP_MIGRATION='0')
