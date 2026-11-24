"""Shared same-PR custody probe for initial publication fake-gh scripts."""

import fcntl
import json
from pathlib import Path

import psutil


def _locked(path):
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(lock, fcntl.LOCK_UN)
        return False


def probe_same_pr_custody(state, pr):
    state = Path(state)
    claim = state / f"claimlock-{pr}"
    global_mutex_locked = _locked(state / ".claimlock.mutex")
    lifecycle_locked = _locked(state / f".pr-lifecycle-{pr}.mutex")
    publication = state / f"publication-{pr}.json"
    publication_exists = publication.exists()
    publication_identity_live = False
    if publication_exists:
        saved = json.loads(publication.read_text()).get("identity")
        try:
            publication_identity_live = (
                saved["boot"]
                == Path("/proc/sys/kernel/random/boot_id").read_text().strip()
                and psutil.Process(saved["pid"]).create_time() == saved["created"]
            )
        except (KeyError, TypeError, ValueError, psutil.Error):
            pass
    return {
        "global_mutex_locked": global_mutex_locked,
        "lifecycle_locked": lifecycle_locked,
        "publication_exists": publication_exists,
        "publication_identity_live": publication_identity_live,
        "generation": (claim / "generation").read_text().strip(),
        "identity": json.loads((claim / "identity.json").read_text()),
        "protocol": json.loads((claim / "repair-protocol.json").read_text()),
    }
