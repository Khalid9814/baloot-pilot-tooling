"""Two machine-local heavy roots, with verified descendant references to a slot."""
import fcntl
import json
import os
import secrets
import socket
import time
from pathlib import Path


class SlotRefused(RuntimeError):
    """An inherited credential could not be tied to a live local lock."""


SLOT_COUNT_FILE = Path(__file__).resolve().parents[1] / ".heavy-slots"


def slot_count(path=None):
    """Machine-local heavy-root capacity: 2 by default; a smaller host may pin 1.

    Fail closed on anything but an exact "1" or "2" so a corrupt setting can
    never widen admission beyond the two fixed lock files.
    """
    path = SLOT_COUNT_FILE if path is None else Path(path)
    if not path.exists():
        return 2
    value = path.read_text().strip()
    if value not in ("1", "2"):
        raise SlotRefused("invalid heavy slot count setting")
    return int(value)


def process_identity(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    if fields[0] in ("Z", "X"):
        raise SlotRefused("slot holder is no longer alive")
    return {"pid": pid, "ppid": int(fields[1]), "session": int(fields[3]),
            "start_ticks": int(fields[19])}


def ancestors():
    result, pid = {}, os.getpid()
    while pid and pid not in result:
        identity = process_identity(pid)
        result[pid] = identity
        pid = identity["ppid"]
    return result


class SlotLease:
    """Every admitted worker holds a shared reference until its receipt is complete.

    Independent roots must first take the slot exclusively. Descendants can join
    its shared lock only after checking the record, holder fd and PID ancestry.
    Shared references keep detached nested workers inside the two-slot limit.
    """
    def __init__(self, prefix, directory):
        self.paths = [Path(f"{prefix}{slot}.lock").absolute() for slot in range(1, slot_count() + 1)]
        self.directory = Path(directory)
        self.machine = {"hostname": socket.gethostname(),
                        "machine_id": Path("/etc/machine-id").read_text().strip(),
                        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
        if not all(self.machine.values()):
            raise SlotRefused("machine identity is unavailable")
        self.fd, self.slot, self.record, self.mode = None, None, None, None
        self.owner_record, self.parent_record, self.credential_path = None, None, None
        self.token_status = "absent"

    @staticmethod
    def open(path):
        return os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)

    @staticmethod
    def read(fd):
        try:
            record = json.loads(os.pread(fd, 16384, 0))
            return record if isinstance(record, dict) else {}
        except (ValueError, UnicodeError):
            return {}

    def verify_header(self, record, slot):
        if (record.get("version") != 1 or record.get("slot") != slot
                or record.get("lock_path") != str(self.paths[slot - 1])
                or not isinstance(record.get("token"), str) or not record["token"]
                or any(record.get(key) != value for key, value in self.machine.items())):
            raise SlotRefused("slot identity does not match this machine/boot/lock")

    def verify(self, record, fd, slot):
        """Return ancestry membership only after proving the record's live lock."""
        self.verify_header(record, slot)
        pid, descriptor = record.get("holder_pid"), record.get("holder_fd")
        if type(pid) is not int or pid <= 0 or type(descriptor) is not int or descriptor < 0:
            raise SlotRefused("slot holder identity is malformed")
        holder = process_identity(pid)
        if (holder["start_ticks"] != record.get("holder_start_ticks")
                or holder["session"] != record.get("holder_session")):
            raise SlotRefused("slot holder PID/session was reused")
        expected = os.fstat(fd)
        actual = os.stat(f"/proc/{pid}/fd/{descriptor}")
        if (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
            raise SlotRefused("slot holder descriptor points at a different lock")
        info = Path(f"/proc/{pid}/fdinfo/{descriptor}").read_text().splitlines()
        if not any(line.split()[2:6] == ["FLOCK", "ADVISORY", "READ", str(pid)]
                   for line in info if line.startswith("lock:")):
            raise SlotRefused("slot holder descriptor has no live shared flock")
        if not isinstance(record.get("receipt"), str) or not record["receipt"]:
            raise SlotRefused("slot owner receipt is unavailable")
        ancestor = ancestors().get(pid)
        # Reparenting can change ppid between snapshots without changing the
        # holder's identity or its relationship to this descendant.
        return ancestor is not None and all(ancestor[key] == holder[key]
                                             for key in ("start_ticks", "session"))

    def reference_path(self, slot, pid):
        return Path(f"{self.paths[slot - 1]}.holder-{pid}.json")

    def read_reference(self, slot, pid):
        try:
            fd = os.open(self.reference_path(slot, pid), os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        try:
            return self.read(fd)
        finally:
            os.close(fd)

    def make_record(self, slot, fd, group_token=None):
        identity = process_identity(os.getpid())
        token = f"{os.getpid()}:{secrets.token_urlsafe(32)}"
        return {"version": 1, **self.machine, "token": token, "group_token": group_token or token,
                "slot": slot, "lock_path": str(self.paths[slot - 1]), "holder_pid": os.getpid(),
                "holder_start_ticks": identity["start_ticks"],
                "holder_session": identity["session"], "holder_fd": fd,
                "receipt": str((self.directory / "receipt.json").resolve())}

    def candidates(self, owner, slot, token):
        if token == owner.get("token"):
            return [owner]
        if token is None:
            return [owner, *(self.read_reference(slot, pid) for pid in ancestors())]
        pid, separator, _ = token.partition(":")
        if separator and pid.isascii() and pid.isdecimal() and len(pid) <= 10:
            return [self.read_reference(slot, int(pid))]
        return []

    def inherit(self, token, detach=False):
        for slot, path in enumerate(self.paths, 1):
            fd = self.open(path)
            try:
                owner = self.read(fd)
                for record in self.candidates(owner, slot, token):
                    if not record or (token is not None and record.get("token") != token):
                        continue
                    try:
                        self.verify_header(owner, slot)
                        if record.get("group_token", record.get("token")) != owner["token"]:
                            raise SlotRefused("reference belongs to an expired slot ownership")
                        related = self.verify(record, fd, slot)
                    except (OSError, ValueError, IndexError, SlotRefused) as exc:
                        if token is not None:
                            raise SlotRefused(f"inherited token rejected: {exc}") from exc
                        continue  # Stale metadata cannot prevent normal acquisition.
                    if not related:
                        if token is not None:
                            self.token_status = "unrelated; normal acquisition required"
                            return False
                        continue
                    try:
                        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    except BlockingIOError as exc:
                        raise SlotRefused("parent slot changed during inheritance") from exc
                    if self.read(fd) != owner or not self.verify(record, fd, slot):
                        raise SlotRefused("parent slot identity changed during inheritance")
                    # Verify ancestry and retain the shared flock first. Publish
                    # our credential only with its final session identity.
                    if detach:
                        os.setsid()
                    own = self.make_record(slot, fd, owner["token"])
                    credential = self.reference_path(slot, os.getpid())
                    temporary = credential.with_suffix(".json.tmp")
                    temporary.write_text(json.dumps(own) + "\n")
                    temporary.replace(credential)
                    self.fd, fd = fd, None
                    self.slot, self.record, self.mode = slot, own, "inherited"
                    self.owner_record, self.parent_record = owner, record
                    self.credential_path = credential
                    self.token_status = "verified" if token is not None else "verified ancestry discovery"
                    return True
            finally:
                if fd is not None:
                    os.close(fd)
        if token is not None:
            raise SlotRefused("inherited token does not identify a live local slot")
        return False

    def acquire(self, detach=False):
        try:
            inherited = self.inherit(os.environ.get("HEAVY_SLOT_TOKEN"), detach=detach)
        finally:
            # Roots detach before queuing; refused credentials also need a
            # surviving observer to finish their INVALID_UNKNOWN receipt.
            if detach and os.getsid(0) != os.getpid():
                os.setsid()
        if inherited:
            (self.directory / "admission-checked").touch()
            return
        (self.directory / "admission-checked").touch()
        while True:
            for slot, path in enumerate(self.paths, 1):
                fd = self.open(path)
                try:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    record = self.make_record(slot, fd)
                    # Waiters must never truncate a live owner's metadata.
                    os.ftruncate(fd, 0)
                    data = (json.dumps(record) + "\n").encode()
                    if os.pwrite(fd, data, 0) != len(data):
                        raise SlotRefused("incomplete slot ownership record")
                    try:
                        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    # flock conversion may release/reacquire: another claimant could
                    # have won that interval. Never launch with its ownership record.
                    if self.read(fd) != record:
                        continue
                    self.verify(record, fd, slot)
                    self.fd, fd = fd, None
                    self.slot, self.record, self.mode = slot, record, "acquired"
                    self.owner_record = record
                    return
                finally:
                    if fd is not None:
                        os.close(fd)
            (self.directory / "slot-waiting").touch()
            time.sleep(2)

    @property
    def token(self):
        return self.record["token"]

    def provenance(self):
        return {"mode": self.mode, "token_status": self.token_status,
                "parent_receipt": self.parent_record["receipt"] if self.parent_record else None,
                "owner": {key: value for key, value in self.owner_record.items()
                          if key not in ("token", "group_token")},
                "reference": {key: value for key, value in self.record.items()
                              if key not in ("token", "group_token")},
                "reference_pid": os.getpid(), "reference_session": os.getsid(0)}

    def close(self):
        if self.fd is not None:
            try:
                if self.credential_path is not None:
                    self.credential_path.unlink(missing_ok=True)
            finally:
                os.close(self.fd)
                self.fd = None
