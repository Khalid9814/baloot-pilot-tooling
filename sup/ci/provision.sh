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
    if [ -n "${PILOT_CI_PYTHON:-}" ] || [ "${GITHUB_ACTIONS:-}" = true ]; then
      : "${PILOT_CI_PYTHON:?hosted CI requires the pinned Python runtime}"
      # Build with distro Python before publishing the pinned interpreter.
      bash "$tree/sup/ci/install_bubblewrap.sh"
      bash "$tree/sup/ci/qualify_python.sh"
    fi
    mkdir -p "$root"
    node_destination=$(python3 -B "$tree/sup/ci/install_node.py" --system-destination)
    [ ! -e "$node_destination" ] && [ ! -L "$node_destination" ] || { echo 'system Node destination must not exist' >&2; exit 2; }
    python3 -B "$tree/sup/ci/install_node.py" --root "$root"
    # Extract/verify without privilege, then publish inside an existing policy bind.
    sudo mkdir -p -- "$(dirname "$node_destination")"
    sudo mv -T -- "$root/node" "$node_destination"
    sudo chown -R root:root -- "$node_destination"
    sudo chmod -R go-w -- "$node_destination"
    export PILOT_NODE_INSTALL="$node_destination"
    export PATH="$PILOT_NODE_INSTALL/bin:$PATH"
    # No extra sandbox mounts: /usr/bin/node and its target share system binds.
    sudo ln -sfn "$PILOT_NODE_INSTALL/bin/node" /usr/bin/node
    # Production PATH is /usr/bin:/bin, not the provisioning PATH above.
    sudo ln -sfn "$PILOT_NODE_INSTALL/bin/npm" /usr/bin/npm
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
