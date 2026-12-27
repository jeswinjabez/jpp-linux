"""Folders on the screen, with Ctrl+C, Ctrl+X and Ctrl+V for files.

Ctrl+C and Ctrl+X only remember the file. Nothing happens on the disk until
Ctrl+V. Pasting never overwrites without asking, and can be undone.
"""
import curses
import os
import shlex
import time

from . import history, system
from .guard import SYSTEM_DIRS
from .ui import S, WORDS

q = shlex.quote
TRASH = os.path.join(history.DIR, "trash")
# Folders where a wrong move stops the server, so j++ asks first.
CAREFUL = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/boot", "/var/lib", "/dev", "/proc", "/sys")
STAY = {"undo", "help", "details", "mouse on", "mouse off", "lock", "unlock"}      # these leave the folder open


def inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def free_name(folder, name):
    """report.pdf, then "report (2).pdf", "report (3).pdf"... the first that is free."""
    stem, ext = os.path.splitext(name)
    n = 2
    while os.path.lexists(os.path.join(folder, name)):
        name = f"{stem} ({n}){ext}"
        n += 1
    return name


def plan(mode, src, folder, name, replace=False):
    """What a paste runs. Returns (commands, undo commands), as lists of shell lines.

    Nothing is ever deleted: a replaced file moves to j++'s own trash, and so does a
    copy that is undone."""
    dest = os.path.join(folder, name)
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{time.monotonic_ns() % 1000000}"
    bin_ = os.path.join(TRASH, stamp)
    cmds, undo = [], []
    if replace:
        old = os.path.join(bin_, "replaced")
        cmds += [f"mkdir -p {q(old)}", f"mv -T -- {q(dest)} {q(os.path.join(old, name))}"]
        undo = [f"mv -T -- {q(os.path.join(old, name))} {q(dest)}"]
    if mode == "copy":
        cmds.append(f"cp -a -T -- {q(src)} {q(dest)}")
        undo = [f"mkdir -p {q(bin_)}", f"mv -T -- {q(dest)} {q(os.path.join(bin_, name))}"] + undo
    else:
        cmds.append(f"mv -T -- {q(src)} {q(dest)}")
        undo = [f"mv -T -- {q(dest)} {q(src)}"] + undo
    return cmds, undo


def refusal(mode, src, folder):
    """Why this paste makes no sense or would break the server, or None."""
    if not os.path.lexists(src):
        return f"{src} isn't there any more."
    real_src, real_folder = os.path.realpath(src), os.path.realpath(folder)
    if os.path.isdir(src) and not os.path.islink(src) and inside(real_folder, real_src):
        return "A folder can't go inside itself."
    if mode == "move" and os.path.normpath(src) in SYSTEM_DIRS:
        return f"The server needs {src} where it is, so I won't move it."
    return None


def needs_root(mode, src, folder):
    if os.geteuid() == 0:
        return False
    if not os.access(folder, os.W_OK | os.X_OK) or not os.access(src, os.R_OK):
        return True
    if mode == "move":
        if not os.access(os.path.dirname(src), os.W_OK | os.X_OK):
            return True
        st, home = os.lstat(src), os.stat(os.path.dirname(src))
        return bool(home.st_mode & 0o1000) and st.st_uid != os.geteuid()      # /tmp: only your own files
    return False


def paste(ui, folder):
    """Ctrl+V. Returns the name of the pasted file, or None."""
    if not ui.clip:
        ui.say("Nothing to paste yet. Pick a file and press Ctrl+C or Ctrl+X first.")
        return None
    mode, src = ui.clip
    why = refusal(mode, src, folder)
    if why:
        ui.say(why, bad=True)
        return None
    name, replace = os.path.basename(src), False
    dest = os.path.join(folder, name)
    if mode == "move" and os.path.realpath(os.path.dirname(src)) == os.path.realpath(folder):
        name = ui.ask(f"It's already in this folder. New name for {name}:")
        if not name:
            return None
        if "/" in name or name in (".", ".."):
            ui.say("A name can't have a / in it.", bad=True)
            return None
        dest = os.path.join(folder, name)
    if os.path.lexists(dest):
        other = free_name(folder, name)
        if mode == "copy" and os.path.realpath(src) == os.path.realpath(dest):
            name = other                        # Ctrl+C, Ctrl+V in the same folder: a second copy
        else:
            i = ui.choose(f"{name} already exists in {folder}",
                          [f"Keep both: the new one becomes {other}", f"Replace the old {name} (undo brings it back)",
                           "Stop"], hint="Type a number")
            if i in (None, 2):
                ui.say("Stopped. Nothing was changed.")
                return None
            name, replace = (other, False) if i == 0 else (name, True)
    dest = os.path.join(folder, name)
    root = needs_root(mode, src, folder)
    cmds, undo = plan(mode, src, folder, name, replace)
    word = "Copy" if mode == "copy" else "Move"
    careful = any(inside(p, c) for c in CAREFUL for p in (dest,) + ((src,) if mode == "move" else ()))
    if root or careful:
        lines = [f"From: {src}", f"To:   {dest}", ""]
        lines += ["These files belong to the system or to somebody else, so be careful.", "", "This runs:"]
        lines += [f"    {'sudo ' if root else ''}{c}" for c in cmds] + ["", "You can undo it with: undo"]
        if not ui.confirm(f"{word} {os.path.basename(src)}?", lines, 1):
            return None
    elif not ui.may_change(f"{word.lower()} {os.path.basename(src)}"):
        return None
    ui.say(f"{'Copying' if mode == 'copy' else 'Moving'} {os.path.basename(src)}...")
    done = 0
    for c in cmds:
        code, out = ui.capture(["sh", "-c", c], root=root, timeout=None)
        if code != 0:
            if replace and done >= 2:           # put the old file back where it was
                ui.capture(["sh", "-c", undo[-1]], root=root)
            ui.fail(f"Couldn't {word.lower()} {os.path.basename(src)}", out, c)
            return None
        done += 1
    history.add(f"{'Copied' if mode == 'copy' else 'Moved'} {src} to {dest}",
                "; ".join(("sudo " if root else "") + c for c in cmds), undo=undo,
                undo_what=f"Take away the copy {dest}" if mode == "copy" else f"Put it back at {src}", root=root)
    if mode == "move":
        ui.clip = None
    ui.say(f"{'Copied' if mode == 'copy' else 'Moved'} to {dest}. Type undo to take it back.")
    return name


def listing(ui, folder):
    """[(name, is folder, size, time)], folders first. Raises OSError when it can't be read."""
    rows = []
    try:
        with os.scandir(folder) as found:
            for e in found:
                try:
                    st = e.stat(follow_symlinks=False)
                    rows.append((e.name, e.is_dir(), st.st_size, st.st_mtime))
                except OSError:
                    rows.append((e.name, False, 0, 0))
    except PermissionError:
        code, out = ui.capture(["find", folder, "-mindepth", "1", "-maxdepth", "1", "-printf", r"%Y %s %T@ %f\n"],
                               root=True)
        if code != 0:
            raise
        for line in out.splitlines():
            kind, size, when, name = line.split(" ", 3)
            rows.append((name, kind == "d", int(size), float(when)))
    return sorted(rows, key=lambda r: (not r[1], r[0].startswith("."), r[0].lower()))


def view(ui, path):
    """Show a text file, or say what else it is."""
    try:
        size = os.stat(path).st_size
        with open(path, "rb") as f:
            data = f.read(400_000)
    except PermissionError:
        code, text = ui.capture(["head", "-c", "400000", path], root=True)
        if code != 0:
            ui.fail(f"Couldn't open {path}", text)
            return
        size, data = len(text), text.encode()
    except OSError as e:
        ui.say(f"Couldn't open {path}: {e.strerror}", bad=True)
        return
    if b"\0" in data[:8000]:
        code, kind = system.run(["file", "-b", path])
        ui.say(f"{os.path.basename(path)} isn't text" + (f": {kind.strip()[:100]}" if code == 0 else "") +
               f" ({system.gigabytes(size)}).")
        return
    text = data.decode(errors="replace")
    ui.page(os.path.basename(path), text + ("\n\n(only the first part is shown)" if size > len(data) else ""),
            command=f"cat {path}")


def open_folder(ui, target=None, hint=""):
    """The folder screen. Typing filters, Enter opens, Ctrl+C, Ctrl+X and Ctrl+V work on files."""
    folder = os.path.abspath(os.path.expanduser(target)) if target else os.getcwd()
    if not os.path.isdir(folder):
        if os.path.isfile(folder):
            view(ui, folder)
        else:
            ui.say(f"There's no folder {target}.", bad=True)
        return
    if hint:
        ui.msg, ui.msg_bad = hint, False
    curses.raw()                    # so Ctrl+C, Ctrl+X, Ctrl+V and Ctrl+Z reach j++ as keys
    try:
        _browse(ui, folder)
    finally:
        ui.backdrop = None
        curses.noraw()
        curses.cbreak()


def outside(fn, *args):
    """Run something that isn't the folder list with Ctrl+C meaning "stop" again."""
    curses.noraw()
    curses.cbreak()
    try:
        return fn(*args)
    finally:
        curses.raw()


def _browse(ui, folder):
    buf, sel, scroll, last, rows, stale = "", 1, 0, None, [], True
    d = S["dot"]
    while True:
        if stale:
            try:
                rows = listing(ui, folder)
            except OSError as e:
                ui.say(f"Couldn't open {folder}: {e.strerror}", bad=True)
                if not last or last == folder:
                    return
                folder = last
                continue
            last, stale = folder, False
        entries = ([("..", True, 0, 0)] if folder != "/" else []) + rows
        words = buf.lower().strip()
        shown = [i for i, r in enumerate(entries) if words in r[0].lower()] if words and not words.isdigit() \
            else list(range(len(entries)))
        sel = max(0, min(sel, len(shown) - 1))
        width = ui.scr.getmaxyx()[1] - 41
        texts = []
        for name, is_dir, size, when in entries:
            cut = ui.clip and ui.clip[1] == os.path.join(folder, name)
            label = name + ("/" if is_dir and name != ".." else "") + \
                (f"  ({'copied' if ui.clip[0] == 'copy' else 'cut'})" if cut else "")
            texts.append("..  (one folder up)" if name == ".." else
                         f"{label[:width - 1]:<{width}}{'' if is_dir else system.gigabytes(size):>9}  "
                         f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(when)) if when else ''}")
        status = [(f"{folder} {d} {len(rows)} {'thing' if len(rows) == 1 else 'things'}", "ok")]
        if ui.clip:
            status.append((f"{'Copied' if ui.clip[0] == 'copy' else 'Cut'}: {ui.clip[1]} {d} Ctrl+V puts it in the "
                           f"open folder", "plain"))
        crumbs = ["j++", "Shared files", "Browse files", os.path.basename(folder) or "/"]
        drawn = ui.pick_rows(shown, texts, sel, lambda i: "blue" if entries[i][1] else None)
        ui.backdrop = (crumbs, drawn, status, [folder, ""])
        scroll, top, fits = ui.frame(
            crumbs, drawn, "", status, buf=buf, hint="Type part of a name or a number, then Enter to open", scroll=scroll,
            focus=(sel, sel), right=[folder, ""],
            keys=[("^C", "copy"), ("^X", "cut"), ("^V", "paste"), ("Enter", "open"), ("\u2190", "folder up"),
                  ("Esc", "back")])
        k = ui.getkey()
        if k is None or k == "resize":
            continue
        picked = entries[shown[sel]] if shown else None
        path = os.path.normpath(os.path.join(folder, picked[0])) if picked else None

        def open_picked(entry):
            nonlocal folder, buf, sel, scroll, stale
            where = os.path.normpath(os.path.join(folder, entry[0]))
            ui.msg, ui.details = "", None
            if entry[1]:
                old = os.path.basename(folder)
                folder, stale = where, True
                buf, sel, scroll = "", 1, 0             # 0 is "..", one folder up
                if entry[0] == "..":
                    came_from.append(old)
            else:
                outside(view, ui, where)
        came_from = []
        if k == "esc":
            if not buf:
                ui.msg, ui.details = "", None
                return
            buf = ""
        elif k in ("^c", "^x"):
            if not picked or picked[0] == "..":
                ui.say("Pick a file or folder first, with the arrows.", bad=True)
                continue
            ui.clip = ("copy" if k == "^c" else "move", path)
            ui.msg, ui.details = "", None
        elif k == "^v":
            name = outside(paste, ui, folder)
            stale = True
            if name:
                buf = ""
                try:
                    names = [r[0] for r in listing(ui, folder)]
                    sel = names.index(name) + (1 if folder != "/" else 0)
                except (OSError, ValueError):
                    pass
        elif k == "enter" and words in WORDS and not shown:
            buf, ui.pending = "", words
        elif k == "enter" and words.isdigit():
            if 0 < int(words) <= len(entries):
                open_picked(entries[int(words) - 1])
            buf = ""
        elif k in ("enter", "right") and picked:
            open_picked(picked)
        elif k == "left" and not buf:
            if folder != "/":
                open_picked(("..", True, 0, 0))
        elif k in ("backspace", "left"):
            buf = buf[:-1]
        elif k == "down":
            sel += 1
        elif k == "up":
            sel = max(0, sel - 1)
        elif k == "pgdn":
            sel += fits
        elif k == "pgup":
            sel = max(0, sel - fits)
        elif k == "home":
            sel = 0
        elif k == "end":
            sel = len(shown)
        elif k == "mouse":
            y, _, what = ui.getclick()
            j = y - top + scroll
            if what in ("up", "down"):
                sel = max(0, sel + (3 if what == "down" else -3))
            elif what and top <= y < top + fits and 0 <= j < len(shown):
                sel = j
                if what == "double":
                    open_picked(entries[shown[j]])
        elif len(k) == 1 and k.isprintable():
            buf += k
        if ui.pending:                           # typed here, or on a file that was open
            word, ui.pending = ui.pending.strip().lower(), None if ui.pending.strip().lower() in STAY else ui.pending
            if ui.pending:
                if word == "back":
                    ui.pending = None
                return
            outside(ui.safely, lambda: ui.handle_word(word, word))
            stale = True
        if came_from:                            # stand on the folder we came out of
            try:
                names = [r[0] for r in listing(ui, folder)]
                sel = names.index(came_from[0]) + (1 if folder != "/" else 0)
            except (OSError, ValueError):
                pass


def start_copy(ui, target=None):
    open_folder(ui, None, "Pick a file and press Ctrl+C. Then open the other folder and press Ctrl+V.")


def start_move(ui, target=None):
    open_folder(ui, None, "Pick a file and press Ctrl+X. Then open the other folder and press Ctrl+V. "
                          "Paste it in the same folder to give it a new name.")
