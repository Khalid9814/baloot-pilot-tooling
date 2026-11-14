#!/bin/bash
# Usage: provision.sh --install|--local TREE ROOT [LOCAL_CODEX_PACKAGE]
# ROOT is disposable and outside TREE. --local never uses apt or the network.
set -euo pipefail
unset GIT_DIR GIT_WORK_TREE
export PYTHONDONTWRITEBYTECODE=1
mode=${1:?expected --install or --local}
tree=${2:?absolute candidate repository required}
root=${3:?absolute disposable provisioning root required}
[[ "$tree" = /* && "$root" = /* && "$HOME" = /* ]] || { echo 'absolute TREE, ROOT and HOME required' >&2; exit 2; }
[ ! -e "$root" ] && [ ! -L "$root" ] || { echo 'provisioning ROOT must not exist' >&2; exit 2; }
case "$root/" in "$tree/"*) echo 'ROOT must be outside TREE' >&2; exit 2;; esac
case "$mode" in
  --install)
    [ "$#" = 3 ] || exit 2
    # No sysctl/AppArmor relaxation. A namespace denial below is a hard failure.
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends bubblewrap libseccomp2 git jq curl strace socat iproute2 \
      nodejs npm python3 python3-yaml python3-jsonschema python3-pyparsing python3-psutil
    mkdir -p "$root"
    # A fresh directory and empty npm config prevent repository/operator .npmrc
    # files from selecting a scoped registry or supplying credentials.
    cd "$root"
    # npm refuses to load the same file for both configuration levels.
    : > "$root/npm-user.npmrc"
    : > "$root/npm-global.npmrc"
    npm view --userconfig="$root/npm-user.npmrc" --globalconfig="$root/npm-global.npmrc" \
      --registry=https://registry.npmjs.org '@openai/codex@0.162.1' --json \
      > "$root/codex-npm-metadata.json"
    python3 - "$root/codex-npm-metadata.json" <<'PY'
import json, sys
metadata = json.load(open(sys.argv[1]))
if metadata.get('name') != '@openai/codex' or metadata.get('version') != '0.162.1':
    raise ValueError('official npm metadata does not match exact Codex pin')
if not metadata['dist']['tarball'].startswith('https://registry.npmjs.org/'):
    raise ValueError('unexpected Codex distribution host')
if not metadata['dist']['integrity'].startswith('sha512-'):
    raise ValueError('missing npm SHA-512 integrity metadata')
PY
    npm install --userconfig="$root/npm-user.npmrc" --globalconfig="$root/npm-global.npmrc" \
      --global --prefix "$root/npm" --registry=https://registry.npmjs.org \
      --ignore-scripts --no-audit --no-fund '@openai/codex@0.162.1'
    cli="$root/npm/lib/node_modules/@openai/codex"
    ;;
  --local)
    [ "$#" = 4 ] || exit 2
    cli=${4:?absolute installed Codex package required for offline local mode}
    mkdir -p "$root"
    ;;
  *) echo 'expected --install or --local' >&2; exit 2;;
esac
exec python3 -B "$tree/sup/ci/prepare.py" --tree "$tree" --root "$root" --codex "$cli" "$mode"
