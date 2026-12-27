"""Everything done in j++, with the real command and how to undo it."""
import json
import os
import time

DIR = os.path.expanduser("~/.local/share/jpp")
FILE = os.path.join(DIR, "history.jsonl")
BACKUPS = os.path.join(DIR, "backups")


def _ensure():
    os.makedirs(DIR, mode=0o700, exist_ok=True)


def add(what, command, undo=None, undo_what=None, root=False):
    """undo is a list of shell command strings that put things back."""
    _ensure()
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what,
             "command": command, "undo": undo, "undo_what": undo_what,
             "root": root, "undone": False}
    with open(FILE, "a") as f:
        f.write(json.dumps(entry) + "\n")


def load():
    if not os.path.exists(FILE):
        return []
    rows = []
    with open(FILE) as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


def _save(rows):
    _ensure()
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
    rows = load()
    if 0 <= index < len(rows):
        rows[index]["undone"] = True
        _save(rows)


def backup_dir():
    path = os.path.join(BACKUPS, time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(path, exist_ok=True)
    return path
