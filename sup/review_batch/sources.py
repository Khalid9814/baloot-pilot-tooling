"""Retain review source bytes before emitting a bounded UTF-8 excerpt."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile


def emit(state, pr, head, source, cap, data):
    digest = hashlib.sha256(data).hexdigest()
    path = Path(state) / f"review-source-{pr}-{head}-{source}-{digest}"
    # Publish a complete file atomically, without replacing any existing inode.
    fd, temporary = tempfile.mkstemp(prefix=".review-source-", dir=state)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f"retained review source differs: {path}")
    finally:
        os.unlink(temporary)
    if len(data) <= cap:
        sys.stdout.buffer.write(data)
        return
    # Decoding the full source also ensures invalid input cannot silently lose bytes.
    data.decode("utf-8")
    shown = data[:cap].decode("utf-8", errors="ignore").encode("utf-8")
    sys.stdout.buffer.write(shown)
    if not shown.endswith(b"\n"):
        sys.stdout.buffer.write(b"\n")
    sys.stdout.buffer.write(
        f"[truncated: shown {len(shown)} of {len(data)} bytes; "
        f"full source sha256={digest} at {path}]\n".encode("utf-8")
    )


if __name__ == "__main__":
    emit(*sys.argv[1:5], int(sys.argv[5]), sys.stdin.buffer.read())
