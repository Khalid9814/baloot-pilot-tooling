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
      ca-certificates bash coreutils findutils diffutils grep sed gawk util-linux procps \
      python3 python3-yaml python3-jsonschema python3-pyparsing python3-psutil python3-markdown-it
    mkdir -p "$root"
    python3 -B "$tree/sup/ci/install_node.py" --root "$root"
    export PILOT_NODE_INSTALL="$root/node"
    export PATH="$PILOT_NODE_INSTALL/bin:$PATH"
    # Only the system-path link needs privilege; archive installation is unprivileged.
    sudo ln -sfn "$PILOT_NODE_INSTALL/bin/node" /usr/bin/node
    # Verify fresh metadata and both tarball byte streams against repo pins
    # before extracting either. No npm dependency fetch or lifecycle scripts.
    python3 -B "$tree/sup/ci/install_codex.py" --root "$root"
    cli="$root/npm/lib/node_modules/@openai/codex"
    ;;
  --local)
    [ "$#" = 4 ] || exit 2
    cli=${4:?absolute installed Codex package required for offline local mode}
    unset PILOT_NODE_INSTALL
    mkdir -p "$root"
    ;;
  *) echo 'expected --install or --local' >&2; exit 2;;
esac
exec python3 -B "$tree/sup/ci/prepare.py" --tree "$tree" --root "$root" --codex "$cli" "$mode"
