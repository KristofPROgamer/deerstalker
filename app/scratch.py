"""Track app-created temporary directories across process exits.

A journal entry and a matching marker identify an allocation. The allocating
process holds a byte-range lock until cleanup completes. Startup can recover
only unlocked allocations under its configured scratch roots.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import stat
import uuid


def _lock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _regular(path):
    attrs = path.lstat()
    return stat.S_ISREG(attrs.st_mode) and not getattr(attrs, "st_file_attributes", 0) & 0x400


def _remove(parent, ident):
    # The UUID from the journal filename supplies the entire basename.
    folder = parent / ("deerstalker-work-" + ident)
    if not folder.exists():
        return True
    if folder.resolve() != folder or folder.parent != parent:
        return False
    marker = folder / ".deerstalker-owner"
    if not marker.is_file() or not _regular(marker) or marker.stat().st_size != len(ident):
        return False
    if marker.read_text(encoding="ascii") != ident:
        return False
    shutil.rmtree(folder)
    return True


@contextmanager
def directory(settings, parent, purpose):
    """Allocate scratch only for this context; preserve the journal on cleanup failure."""
    parent = Path(parent).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    records = Path(settings.app_data_dir).resolve() / ".scratch-leases"
    records.mkdir(parents=True, exist_ok=True)
    ident = uuid.uuid4().hex
    journal = records / (ident + ".lease")
    folder = parent / ("deerstalker-work-" + ident)
    cleaned = False
    try:
        with journal.open("x+b") as owner:
            _lock(owner)
            owner.write(json.dumps({"parent": str(parent), "purpose": purpose}).encode())
            owner.flush()
            os.fsync(owner.fileno())
            folder.mkdir()
            (folder / ".deerstalker-owner").write_text(ident, encoding="ascii")
            try:
                yield folder
            finally:
                cleaned = _remove(parent, ident)
                if not cleaned:
                    raise RuntimeError("Scratch ownership changed during use")
    finally:
        if cleaned:
            journal.unlink(missing_ok=True)


def recover(settings):
    """Sweep qualified stale allocations and leave active/unknown directories intact."""
    data = Path(settings.app_data_dir).resolve()
    records = data / ".scratch-leases"
    recovered = 0
    if not records.is_dir() or records.resolve() != records:
        return 0
    allowed = {"archive": (data / "tmp").resolve(), "analysis": (data / "tmp/analysis").resolve(),
               "phone": Path(settings.portable_stage_dir or data / "tmp").resolve()}
    for journal in records.glob("*.lease"):
        if len(journal.stem) != 32 or any(c not in "0123456789abcdef" for c in journal.stem):
            continue
        try:
            if not _regular(journal):
                continue
            with journal.open("r+b") as owner:
                _lock(owner)
                info = json.loads(owner.read(8192))
                parent = allowed.get(info["purpose"])
                if parent is None or str(parent) != info["parent"] or not _remove(parent, journal.stem):
                    continue
            journal.unlink(missing_ok=True)
            recovered += 1
        except (OSError, ValueError, KeyError, TypeError):
            # A live process may hold the lock. Unknown legacy scratch is left
            # in place rather than adopted by filename or modification time.
            continue
    return recovered
