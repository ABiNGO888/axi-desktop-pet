"""Best-effort monitor for files moved into the user's OS trash/recycle bin.

Only directory-entry metadata is inspected. File names and contents are never
stored, logged, or transmitted. Permanent deletion that bypasses the OS trash
is not observable here; a trusted Agent may instead send axi_deleted after
confirming that the file deletion succeeded.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import sys
from pathlib import Path


def _trash_directories():
    home = Path.home()
    if os.name == 'nt':
        try:
            mask = ctypes.windll.kernel32.GetLogicalDrives()
        except Exception:
            mask = 0
        for index in range(26):
            if not (mask & (1 << index)):
                continue
            root = Path(f'{chr(65 + index)}:\\$Recycle.Bin')
            try:
                for child in root.iterdir():
                    if child.is_dir():
                        yield child
            except OSError:
                continue
        return

    if sys.platform == 'darwin':
        yield home / '.Trash'
        # External volumes use /.Trashes/<uid> when available.
        uid = str(os.getuid())
        volumes = Path('/Volumes')
        try:
            for volume in volumes.iterdir():
                yield volume / '.Trashes' / uid
        except OSError:
            pass
        return

    # XDG trash (useful for Linux development/test environments).
    yield home / '.local' / 'share' / 'Trash' / 'files'


def _entry_identity(directory: Path, entry):
    try:
        if os.name == 'nt' and not entry.name.startswith('$I'):
            return None
        if entry.name == '.DS_Store':
            return None
        st = entry.stat(follow_symlinks=False)
        # Hash the leaf name only as a final disambiguator; never retain plaintext.
        leaf_hash = hashlib.sha256(entry.name.encode('utf-8', 'surrogatepass')).hexdigest()[:16]
        return (str(directory), int(getattr(st, 'st_ino', 0)), int(st.st_mtime_ns), int(st.st_size), leaf_hash)
    except (OSError, UnicodeError, ValueError):
        return None


def snapshot_trash():
    """Return an in-memory set of metadata identities for trash entries."""
    found = set()
    seen_dirs = set()
    for directory in _trash_directories():
        key = str(directory)
        if key in seen_dirs:
            continue
        seen_dirs.add(key)
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    identity = _entry_identity(directory, entry)
                    if identity is not None:
                        found.add(identity)
        except OSError:
            continue
    return found


class TrashMonitor:
    """Detect newly added trash entries; existing items at startup are ignored.

    snapshot_fn is injectable so the event logic can be tested without touching
    a real Recycle Bin or Trash directory.
    """
    def __init__(self, snapshot_fn=None):
        self._snapshot_fn = snapshot_fn or snapshot_trash
        try:
            self._known = set(self._snapshot_fn())
        except Exception:
            self._known = set()

    def poll(self):
        try:
            current = set(self._snapshot_fn())
        except Exception:
            return False
        added = current - self._known
        self._known = current
        return bool(added)
