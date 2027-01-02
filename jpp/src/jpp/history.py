"""Everything done in j++, with the real command and how to undo it.

Each person has a history of their own, for undo. Every change also goes to the log of the
server (journalctl -t jpp-audit), where nobody can change it afterwards.
"""
import contextlib
import fcntl
import json
import os
import subprocess
import time

DIR = os.path.expanduser("~/.local/share/jpp")
FILE = os.path.join(DIR, "history.jsonl")
BACKUPS = os.path.join(DIR, "backups")
heard = None                        # trail.py wants to know about every new one


def _ensure():
    os.makedirs(DIR, mode=0o700, exist_ok=True)


@contextlib.contextmanager
def _alone():
    """j++ can be open twice. Only one of them writes at a time."""
    _ensure()
    with open(FILE + ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def audit(what, command):
    """One line in the log of the server. Linux itself notes who wrote it."""
    from .report import redact
    note = {"who": os.environ.get("SUDO_USER") or "", "from": (os.environ.get("SSH_CONNECTION", "").split() or [""])[0],
            "what": what, "command": redact(command)[:4000]}
    try:
        subprocess.run(["logger", "-t", "jpp-audit", "-p", "authpriv.notice", "--size", "8KiB", "--", json.dumps(note)],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def add(what, command, undo=None, undo_what=None, root=False, look=False, took=None, wrote=None):
    """undo is a list of shell command strings that put things back. look: nothing was changed.
    wrote: {file: a mark of what was in it afterwards}, to see later whether it is still like that."""
    if not look:
        audit(what, command)
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what,
             "command": command, "undo": undo, "undo_what": undo_what,
             "root": root, "undone": False}
    if took is not None:
        entry["took"] = took                # seconds, for "how long does a backup take"
    if wrote:
        entry["wrote"] = wrote
    with _alone(), open(FILE, "a") as f:
        f.write(json.dumps(entry) + "\n")
    if heard:
        heard(entry)


def load():
    if not os.path.exists(FILE):
        return []
    rows = []
    with open(FILE, errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("time", "what", "command")):
                undo = r.get("undo")
                r["undo"] = undo if isinstance(undo, list) and all(isinstance(c, str) for c in undo) else None
                rows.append(r)
    return rows


def _save(rows):
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    os.replace(tmp, FILE)


def last_undoable():
    rows = load()
    for i in range(len(rows) - 1, -1, -1):
        if rows[i].get("undo") and not rows[i].get("undone"):
            return i, rows[i]
    return None, None


def mark_undone(index):
    with _alone():
        rows = load()
        if 0 <= index < len(rows):
            rows[index]["undone"] = True
            _save(rows)


def forget_undo(paths):
    """These were deleted for good: what needs them can't be undone any more."""
    with _alone():
        rows, changed = load(), False
        for r in rows:
            if r.get("undo") and not r.get("undone") and any(p in line for p in paths for line in r["undo"]):
                r["undo"], changed = None, True
        if changed:
            _save(rows)


def backup_dir():
    """A new, empty folder for the old version of something."""
    base, n = os.path.join(BACKUPS, time.strftime("%Y%m%d-%H%M%S")), 1
    path = base
    while os.path.exists(path):
        n += 1
        path = f"{base}-{n}"
    os.makedirs(path, mode=0o700)
    return path
