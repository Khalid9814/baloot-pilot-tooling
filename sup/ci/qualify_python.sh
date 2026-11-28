#!/bin/bash
# setup-python installs beneath the production read-only /usr bind, not /opt.
set -euo pipefail
runtime=${PILOT_CI_PYTHON:?pinned setup-python interpreter required}
expected=/usr/local/lib/pilot-python/Python/3.12.16/x64
[ "$(readlink -f -- "$runtime")" = "$expected/bin/python3.12" ] || {
  echo 'unexpected CI Python location' >&2; exit 2;
}
[ "$("$runtime" -I -c 'import platform; print(platform.python_version())')" = 3.12.16 ]
"$runtime" -I -m pip install --disable-pip-version-check --no-input \
  PyYAML==6.0.1 jsonschema==4.10.3 pyparsing==3.1.1 psutil==5.9.8 \
  markdown-it-py==3.0.0 attrs==23.2.0 pyrsistent==0.20.0 mdurl==0.1.2 \
  tenacity==9.2.1
# apt has finished; publish the same interpreter at the production PATH.
sudo chown -R root:root /usr/local/lib/pilot-python
sudo chmod -R go-w /usr/local/lib/pilot-python
# setup-python exports LD_LIBRARY_PATH, but production deliberately clears it.
# Register the verified runtime library in the already-bound system loader cache.
printf '%s\n' "$expected/lib" | sudo tee /etc/ld.so.conf.d/pilot-python.conf >/dev/null
sudo ldconfig
sudo ln -sfn "$expected/bin/python3.12" /usr/bin/python3
env -i PATH=/usr/bin:/bin /usr/bin/python3 -I -c 'import yaml, jsonschema, pyparsing, psutil, markdown_it, tenacity'
