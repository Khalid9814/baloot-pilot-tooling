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
import urllib.error
import urllib.request

API = 'https://api.github.com'
REPO = 'KhalidWorks/Autopilot-tooling'
CONTEXT = 'pilot-gate'
STATES = ('pending', 'success', 'failure', 'error')
RESPONSE_BODY_LIMIT = 1048576


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect would forward the Authorization header (and may turn POST into GET): fail closed.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            fp.close()
        raise urllib.error.HTTPError(req.full_url, code, 'redirect refused', headers, None)


_OPENER = urllib.request.build_opener(_NoRedirect)


def request(method, path, token, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, method=method, data=data, headers={
        'Accept': 'application/vnd.github+json', 'Authorization': 'Bearer ' + token,
        'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'pilot-gate-status'})
    with _OPENER.open(req, timeout=30) as response:
        body = response.read(RESPONSE_BODY_LIMIT + 1)
    if len(body) > RESPONSE_BODY_LIMIT:
        raise ValueError('GitHub API response exceeds 1048576 bytes')
    if not body:
        return None
    try:
        text = body.decode('utf-8')
    except UnicodeDecodeError:
        raise ValueError('GitHub API response is not valid UTF-8') from None
    result = json.loads(text)
    if not isinstance(result, dict):
        raise ValueError('GitHub API response must be a JSON object')
    return result


def _read_private(path, *, secret):
    # Open without following links, then check the opened file itself (no stat/read race).
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or (secret and info.st_mode & 0o077):
            name = Path(path).name
            hint = ' and readable by this user only (chmod 600)' if secret else ''
            raise ValueError(f'pilot-gate {name} must be a regular file owned{hint}')
        with os.fdopen(fd, 'rb') as handle:
            fd = None
            return handle.read(65536)
    finally:
        if fd is not None:
            os.close(fd)


def load_config(directory):
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir() or directory.stat().st_mode & 0o077:
        raise ValueError('pilot-gate config must be a private directory (chmod 700), not a symlink')
    try:
        key = _read_private(directory / 'key.pem', secret=True)
        client_id = _read_private(directory / 'client-id', secret=False).decode().strip()
    except OSError as exc:  # O_NOFOLLOW on a symlink raises ELOOP
        raise ValueError('pilot-gate config file missing or a symlink: ' + type(exc).__name__) from None
    if not re.fullmatch(r'Iv[0-9A-Za-z.]{8,40}', client_id):
        raise ValueError('pilot-gate client-id is not a GitHub App Client ID')
    return client_id, key


def installation_token(client_id, key, *, now=None):
    import jwt  # PyJWT, installed on the supervisor host; documented GitHub App flow
    now = int(time.time() if now is None else now)
    app_jwt = jwt.encode({'iat': now - 60, 'exp': now + 540, 'iss': client_id}, key, algorithm='RS256')
    installation = request('GET', f'/repos/{REPO}/installation', app_jwt)
    granted = request('POST', f"/app/installations/{int(installation['id'])}/access_tokens", app_jwt,
                      {'repositories': [REPO.split('/')[1]], 'permissions': {'statuses': 'write'}})
    return granted['token'], granted.get('permissions')


def publish(sha, state, description, target_url=None, *, config_dir):
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('sha must be a full 40-character lowercase commit id')
    if state not in STATES:
        raise ValueError('invalid status state')
    client_id, key = load_config(config_dir)
    body = {'state': state, 'context': CONTEXT, 'description': description[:140]}
    if target_url:
        body['target_url'] = target_url
    token, permissions = installation_token(client_id, key)
    try:
        # GitHub may add read-only metadata; anything wider is refused (the token is still revoked below).
        if permissions not in ({'statuses': 'write'}, {'statuses': 'write', 'metadata': 'read'}):
            raise ValueError('installation token permissions differ from statuses: write')
        row = request('POST', f'/repos/{REPO}/statuses/{sha}', token, body)
    finally:
        try:
            request('DELETE', '/installation/token', token)  # revoke at once; never reused
        except Exception as exc:
            try:
                print(f'pilot-gate token revocation failed: {type(exc).__name__}', file=sys.stderr)
            except Exception:
                pass
    status_url = row.get('url')
    if (row.get('context') != CONTEXT or row.get('state') != state
            or not isinstance(status_url, str)
            or status_url.rsplit('/statuses/', 1)[-1] != sha):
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
