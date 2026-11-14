"""Read the current explicit worker closure; emit one standalone transport script."""
import hashlib
from pathlib import Path


def read_cmdlink(path):
    path=Path(path)
    raw=path.read_text()
    start='# BEGIN cmdlink sync payload\n'
    end='# END cmdlink sync payload\n'
    if start not in raw:
        # Already assembled standalone workers and explicit legacy fixtures.
        # Never fall back here when a declared closure is missing or corrupt.
        return raw
    if raw.count(start)!=1 or raw.count(end)!=1:raise ValueError('ambiguous cmdlink closure')
    begin=raw.index(start);finish=raw.index(end,begin)+len(end)
    include=raw[begin:finish]
    payload=(path.parent/'cmdlink/sync-payload.sh').read_bytes()
    pin=hashlib.sha256(payload).hexdigest()
    expected=(start+
        '_cmdlink_payload="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cmdlink/sync-payload.sh"\n'+
        '[ "$(sha256sum "$_cmdlink_payload" | cut -d\' \' -f1)" = "'+pin+'" ] || { echo \'cmdlink payload identity mismatch\' >&2; exit 1; }\n'+
        '. "$_cmdlink_payload"\nunset _cmdlink_payload\n'+end)
    if include!=expected:raise ValueError('cmdlink closure digest or wiring mismatch')
    return raw[:begin]+payload.decode()+raw[finish:]
