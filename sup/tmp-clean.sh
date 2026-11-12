#!/bin/bash
# Unknown legacy owners are protected; producers hold resource lifetime locks.
set -euo pipefail
exec python3 "$(dirname "${BASH_SOURCE[0]}")/resource_lifetime.py" sweep
