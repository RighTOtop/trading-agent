"""Small file and number helpers shared across the package."""
from __future__ import annotations

import json
import os
from pathlib import Path


def num(x, default=0.0):
    """float(x), or `default` for None / NaN / anything that is not a number."""
    try:
        v = float(x)
        return default if v != v else v
    except (TypeError, ValueError):
        return default


def owner_note(d):
    """The note for the owner in a decision or journal entry. Entries written before v0.3 used another key name."""
    if not isinstance(d, dict):
        return None
    return d.get("notes_for_owner") or next((v for k, v in d.items() if k.startswith("notes_for_") and v), None)


def rjson(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def wjson(path, obj, indent=2):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent, default=str)


def read_text(path, limit=None, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        return text[:limit] if limit else text
    except FileNotFoundError:
        return default


def write_text(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read_jsonl(path, last=None):
    """Parsed lines of a JSON-lines file (the last `last` of them); [] if it does not exist."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in (lines[-last:] if last else lines):
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue          # a half-written line must not take the whole log down
    return out


def append_jsonl(path, entry):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


class FileLock:
    """Non-blocking single-instance lock (msvcrt on Windows, fcntl elsewhere).

        lock = FileLock(path)
        if not lock.acquire():
            return            # another copy is running
    """

    def __init__(self, path):
        self.path, self._fh = str(path), None

    def acquire(self) -> bool:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "w")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self._fh.close()
            self._fh = None
            return False

    def release(self):
        if self._fh:
            self._fh.close()      # closing the handle drops the lock on both platforms
            self._fh = None
