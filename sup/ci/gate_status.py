"""Publish the `pilot-gate` commit status as the dedicated GitHub App (owner decision F-1, 2026-11-17).

The ruleset on `main` requires `pilot-gate` from this App only, so a status from any other writer
never satisfies it. Hosted qualification publishes it through actions/create-github-app-token; the
local tier (`sup/ci/local_qual.sh`) publishes it through this module on the supervisor host.

Configuration lives outside the repository in PILOT_GATE_DIR (default ~/.config/pilot-gate):
`client-id` (the App's Client ID, not secret) and `key.pem` (the App private key, mode 0600).
The key and every token stay in memory; nothing secret is printed or written.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import urllib.request

API = 'https://api.github.com'
REPO = 'Khalid9814/baloot-pilot-tooling'
CONTEXT = 'pilot-gate'
STATES = ('pending', 'success', 'failure', 'error')


def request(method, path, token, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, method=method, data=data, headers={
        'Accept': 'application/vnd.github+json', 'Authorization': 'Bearer ' + token,
        'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'pilot-gate-status'})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read() or b'null')


def load_config(directory):
    directory = Path(directory)
    key_path = directory / 'key.pem'
    if directory.is_symlink() or key_path.is_symlink():
        raise ValueError('pilot-gate config must not be a symlink')
    mode = key_path.stat().st_mode
    if not stat.S_ISREG(mode) or mode & 0o077:
        raise ValueError('pilot-gate key must be a regular file readable by its owner only (chmod 600)')
    client_id = (directory / 'client-id').read_text().strip()
    if not re.fullmatch(r'Iv[0-9A-Za-z.]{8,40}', client_id):
        raise ValueError('pilot-gate client-id is not a GitHub App Client ID')
    return client_id, key_path.read_bytes()


def installation_token(client_id, key, *, now=None):
    import jwt  # PyJWT, installed on the supervisor host; documented GitHub App flow
    now = int(time.time() if now is None else now)
    app_jwt = jwt.encode({'iat': now - 60, 'exp': now + 540, 'iss': client_id}, key, algorithm='RS256')
    installation = request('GET', f'/repos/{REPO}/installation', app_jwt)
    granted = request('POST', f"/app/installations/{int(installation['id'])}/access_tokens", app_jwt,
                      {'repositories': [REPO.split('/')[1]], 'permissions': {'statuses': 'write'}})
    return granted['token']


def publish(sha, state, description, target_url=None, *, config_dir):
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('sha must be a full 40-character lowercase commit id')
    if state not in STATES:
        raise ValueError('invalid status state')
    client_id, key = load_config(config_dir)
    body = {'state': state, 'context': CONTEXT, 'description': description[:140]}
    if target_url:
        body['target_url'] = target_url
    row = request('POST', f'/repos/{REPO}/statuses/{sha}', installation_token(client_id, key), body)
    if row.get('context') != CONTEXT or row.get('state') != state:
        raise ValueError('GitHub did not record the requested pilot-gate status')
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('sha')
    parser.add_argument('state', choices=STATES)
    parser.add_argument('description')
    parser.add_argument('--target-url')
    args = parser.parse_args(argv)
    config_dir = os.environ.get('PILOT_GATE_DIR', os.path.expanduser('~/.config/pilot-gate'))
    try:
        publish(args.sha, args.state, args.description, args.target_url, config_dir=config_dir)
    except Exception as exc:  # never echo request headers or tokens
        print(f'pilot-gate status not published: {type(exc).__name__}: {exc}', file=sys.stderr)
        return 1
    print(f'pilot-gate {args.state} on {args.sha}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
