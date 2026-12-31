"""Folders on the screen, with Ctrl+C, Ctrl+X and Ctrl+V for files.

Ctrl+C and Ctrl+X only remember the file. Nothing happens on the disk until
Ctrl+V. Pasting never overwrites without asking, and can be undone.
"""
import curses
import json
import os
import re
import shlex
import shutil
import tarfile
import time
import zipfile

from . import configs, history, system
from .steps import (ACTIONS, Put, Run, absolute, action, carry_out, free_path, guided, is_host, lines_of, look, menu, need, needs_admin,
                    table, there)
from .things import Again, Thing
from .ui import S, WORDS, Here

q = shlex.quote
TRASH = os.path.join(history.DIR, "trash")
# Folders where a wrong move stops the server, so j++ asks first.
CAREFUL = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/boot", "/var/lib", "/dev", "/proc", "/sys")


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
    if mode == "move" and src != TRASH and inside(src, TRASH) and inside(folder, TRASH):
        return "That is in the Trash already. To get the room back, type: empty the trash"
    return system.needed(src) if mode == "move" else None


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
    mode, sources = ui.clip
    if len(sources) > 1:
        return paste_many(ui, mode, sources, folder)
    src = sources[0]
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
                           "Stop"])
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


def paste_many(ui, mode, sources, folder):
    """Copy or move several things in one go. Returns the name of the first, or None."""
    word = "Copy" if mode == "copy" else "Move"
    home = any(os.path.realpath(os.path.dirname(s)) == os.path.realpath(folder) for s in sources)
    why = next((w for w in (refusal(mode, s, folder) for s in sources) if w), None) or ("They are already in this folder." if home and mode == "move" else None)
    if why:
        ui.say(why, bad=True)
        return None
    names = {s: os.path.basename(s) for s in sources}
    double = [s for s, n in names.items() if os.path.lexists(os.path.join(folder, n))]
    replace = False
    if double and not home:
        i = ui.choose(f"{len(double)} of them {'is' if len(double) == 1 else 'are'} already in {folder}",
                      ["Keep both: the new ones get another name", "Replace the old ones (undo brings them back)", "Stop"])
        if i in (None, 2):
            ui.say("Stopped. Nothing was changed.")
            return None
        replace = i == 1
    steps = []
    for s in sources:
        old = s in double
        if old and not replace:
            names[s] = free_name(folder, names[s])
        cmds, undo = plan(mode, s, folder, names[s], old and replace)
        root = needs_root(mode, s, folder)
        if old and replace:
            steps += [Run(cmds[0], root=root), Run(cmds[1], undo=undo[-1], root=root)]
            undo = undo[:-1]
        steps.append(Run(cmds[-1], undo=undo, root=root, timeout=None))
    ask = any(s.root for s in steps) or any(inside(p, c) for c in CAREFUL for p in (folder, *(sources if mode == "move" else ())))
    if not carry_out(ui, f"{word} {len(sources)} things to {folder}?", steps, f"{'Copied' if mode == 'copy' else 'Moved'} {len(sources)} things to {folder}.", ask=ask):
        return None
    if mode == "move":
        ui.clip = None
    return names[sources[0]]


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


# ---------- the folder screen ----------

HELP = """This screen shows a folder.

Enter or Right: open a folder or read a file. The line .. is one folder up. Esc: back to where you were.
One click chooses a line, a double click opens it. The right button shows what you can do with it, and next to
the names it shows what you can do with the folder, like Paste. Ctrl+A chooses everything here.

Ctrl+C: copy. Ctrl+X: cut, to move it. Ctrl+V: paste into the folder that is open.
Ctrl+R: give it another name. Del: move it to the Trash. Ctrl+N: make a new file or folder.

In the input box you can type:
    part of a name          shows only what fits
    /var/www or ../shop     goes to that folder
    new folder reports      and other plain English, like: zip shop, or who can open shop
    ls -l                   any Linux command, it runs in this folder

Everything here can be taken back: type undo."""


def open_folder(ui, target=None, hint="", pick=None):
    """The folder screen. With pick ("file", "folder" or "any") it gives back what was chosen."""
    folder = absolute(target) if target else getattr(ui, "folder", None) or os.path.expanduser("~")
    if not os.path.isdir(folder):
        folder = "/"
    if hint:
        ui.msg, ui.msg_bad = hint, False
    behind = ui.backdrop
    curses.raw()                    # so Ctrl+C, Ctrl+X, Ctrl+V and Ctrl+Z reach j++ as keys
    try:
        return _browse(ui, folder, pick)
    finally:
        ui.backdrop = behind
        curses.noraw()
        curses.cbreak()


def pick(ui, kind="any"):
    """Choose a file or folder with the arrows. Returns its path, or None."""
    return open_folder(ui, hint={"file": "Open the folder and press Enter on the file.",
                                 "folder": "Open the folder you mean, then pick the first line: this folder.",
                                 "any": "Press Enter on a file. For a folder: open it, then pick the first line."}[kind], pick=kind)


def outside(fn, *args):
    """Run something that isn't the folder list with Ctrl+C meaning "stop" again."""
    curses.noraw()
    curses.cbreak()
    try:
        return fn(*args)
    finally:
        curses.raw()


def is_a_path(text):
    return text in ("~", "..", "/") or bool(re.match(r"(/|~/|\.\.?/)", text)) and " " not in text.replace("\\ ", "")


PACKED = re.compile(r"\.(zip|tgz|tbz2?|txz|7z|rar|tar(\.\w+)?)$", re.I)


def the_thing(folder, entry, many, wish):
    """What a line of the folder screen is about, for its menu. What the menu wants from the screen goes in wish."""
    path = os.path.join(folder, entry[0])
    if entry[0] in many and len(many) > 1:
        return Thing("files", folder, title=f"{len(many)} things", paths=[os.path.join(folder, n) for n in sorted(many)], wish=wish)
    return file_thing(path, entry[1], wish)


def file_thing(path, is_folder=None, wish=None):
    is_folder = os.path.isdir(path) if is_folder is None else is_folder
    return Thing("folder" if is_folder else "packed" if PACKED.search(path) else "file", path, title=os.path.basename(path) or path, wish=wish)


def take(ui, mode, paths):
    """Remember what to copy or move, for a paste."""
    ui.clip = (mode, list(paths))
    ui.msg, ui.details = "", None
    what = os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} things"
    if ui.running and not ui.running.startswith("files.open") or not getattr(ui, "folder", None):
        ui.say(f"{'Copied' if mode == 'copy' else 'Cut'} {what}. Open the folder where it goes, and paste it there with the right mouse button or Ctrl+V.")


THIS = "\0"             # the line "use this folder", which can't be the name of a file


def _browse(ui, folder, choosing=None):
    buf, sel, scroll, last, rows, stale, land = "", None, 0, None, [], True, None
    many, wants, wish, aimed, was = set(), "", [], None, None          # many: the names chosen with "Select all"
    d = S["dot"]
    while True:
        if stale:
            try:
                rows = listing(ui, folder)
            except OSError as e:
                ui.say(f"Couldn't open {folder}: {e.strerror}", bad=True)
                if not last or last == folder:
                    return None
                folder = last
                continue
            many = many & {r[0] for r in rows} if last == folder else set()
            last, stale = folder, False
            ui.folder = folder
            if was is not None:                          # after a menu: stand on what is new
                new_ones = [r[0] for r in rows if r[0] not in was]
                land, was = new_ones[0] if len(new_ones) == 1 else land, None
        entries = ([(THIS, True, 0, 0)] if choosing in ("folder", "any") else []) + \
            ([("..", True, 0, 0)] if folder != "/" else []) + rows
        first = len(entries) - len(rows)
        if land is not None:                             # stand on this name
            sel = next((n for n, r in enumerate(entries) if r[0] == land), first)
            land = None
        if sel is None:
            sel = 0 if choosing == "folder" else first
        words = buf.lower().strip()
        shown = [i for i, r in enumerate(entries) if words in r[0].lower()] if words and not words.isdigit() \
            else list(range(len(entries)))
        sel = max(0, min(sel, len(shown) - 1))
        width = ui.scr.getmaxyx()[1] - 41
        texts = []
        for name, is_dir, size, when in entries:
            cut = ui.clip and os.path.join(folder, name) in ui.clip[1]
            label = name + ("/" if is_dir and name != ".." else "") + \
                (f"  ({'copied' if ui.clip[0] == 'copy' else 'cut'})" if cut else "")
            texts.append(f"Use this folder: {folder}" if name == THIS else "..  (one folder up)" if name == ".." else
                         f"{label[:width - 1]:<{width}}{'' if is_dir else system.gigabytes(size):>9}  "
                         f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(when)) if when else ''}")
        status = [(f"{folder} {d} {len(rows)} {'thing' if len(rows) == 1 else 'things'}", "ok")]
        if ui.clip and not choosing:
            status.append((f"{'Copied' if ui.clip[0] == 'copy' else 'Cut'}: {ui.clip[1][0] if len(ui.clip[1]) == 1 else str(len(ui.clip[1])) + ' things'} {d} "
                           f"Ctrl+V puts {'it' if len(ui.clip[1]) == 1 else 'them'} in the open folder", "plain"))
        if many:
            status.insert(1, (f"{system.many(len(many), 'thing')} chosen {d} Esc lets go", "warn"))
        crumbs = ["j++", "Files and storage", "Browse files", os.path.basename(folder) or "/"]
        drawn = ui.pick_rows(shown, texts, sel, lambda i: "yellow" if entries[i][0] in many else "blue" if entries[i][1] else None)
        ui.backdrop = (crumbs, drawn, status, [folder, ""])
        keys = [("Enter", "open"), ("?", "help"), ("Esc", "back")]
        if not choosing:
            keys = [("Enter", "open"), ("^C", "copy"), ("^X", "cut"), ("^V", "paste"), ("^R", "rename"), ("Del", "trash"),
                    ("^N", "new"), ("?", "help"), ("Esc", "back")]
        scroll, top, fits = ui.frame(
            crumbs, drawn, "", status, buf=buf, scroll=scroll,
            focus=(sel, sel), right=[folder, ""], keys=keys)
        picked = entries[shown[sel]] if shown else None
        if wants:                                        # the menu of the right button, with its line chosen
            thing = the_thing(folder, picked, many, wish) if wants == "line" else Thing("here", folder, title=os.path.basename(folder) or "/", wish=wish, chosen=bool(many))
            wants, was = "", {r[0] for r in rows}
            try:
                os.chdir(folder)
            except OSError:
                pass
            outside(ui.safely, lambda: ui.context(thing))
            stale, k = True, "enter" if "open" in wish else "menu"
            many = {r[0] for r in rows} if "all" in wish else set() if "none" in wish else many
            wish.clear()
        else:
            k, y, what = ui._mouse_key(ui.getkey())
        if k in (None, "", "resize"):
            continue
        path = os.path.normpath(os.path.join(folder, picked[0])) if picked and picked[0] != THIS else None
        real = picked and picked[0] not in (THIS, "..")

        def go(where):
            nonlocal folder, buf, sel, scroll, stale, land
            ui.msg, ui.details = "", None
            if folder != "/" and where == os.path.dirname(folder):
                land = os.path.basename(folder)          # stand on the folder we came out of
            folder, stale, buf, sel, scroll = where, True, "", None, 0

        def open_entry(entry):
            """Returns the chosen path when something was picked."""
            nonlocal buf
            if entry[0] == THIS:
                return folder
            where = os.path.normpath(os.path.join(folder, entry[0]))
            if entry[1]:
                go(where)
            elif choosing in ("file", "any"):
                return where
            elif choosing != "folder":
                ui.msg, ui.details, buf = "", None, ""
                outside(zip_look if PACKED.search(where) else view, ui, where)
            return None

        def do(fn, *args):
            """Run a job of j++ in this folder and look again."""
            nonlocal stale
            try:
                os.chdir(folder)
            except OSError:
                pass
            before, deep = ui.stack, len(ui.stack)
            outside(ui.safely, lambda: fn(*args))
            if not ui.pending and (ui.stack is not before or len(before) > deep):
                ui.pending = Here()             # it opened a screen of its own, so the folder closes
            stale = True

        if k in ("esc", "^c") and buf:
            buf = ""
        elif k == "esc" and many:
            many = set()
        elif k == "^a" and not choosing:
            many = {r[0] for r in rows}
        elif k in ("^c", "^x", "delete") and many:
            paths = [os.path.join(folder, r[0]) for r in rows if r[0] in many]
            if k == "delete":
                do(trash_many, ui, paths)
            else:
                take(ui, "copy" if k == "^c" else "move", paths)
                many = set()
        elif k in ("esc", "place"):
            ui.msg, ui.details = "", None
            return None
        elif k == "?" and not buf:
            outside(ui.page, "Help for this folder", HELP)
        elif k in ("^c", "^x", "^r", "delete") and not choosing:
            if not real:
                ui.say("Choose a file or folder first, with the arrows or a click.", bad=True)
            elif k in ("^c", "^x"):
                take(ui, "copy" if k == "^c" else "move", [path])
            elif k == "^r":
                before = {r[0] for r in rows}
                do(rename, ui, path)
                try:
                    land = next((r[0] for r in listing(ui, folder) if r[0] not in before), picked[0])
                except OSError:
                    pass
            else:
                do(trash, ui, path)
        elif k == "^c":
            return None
        elif k == "^n" and not choosing:
            do(new, ui, None, folder)
        elif k == "^v" and not choosing:
            name = outside(paste, ui, folder)
            stale = True
            if name:
                buf, land = "", name
        elif k == "enter" and words.isdigit():
            if 0 < int(words) <= len(entries):
                chosen = open_entry(entries[int(words) - 1])
                if chosen:
                    return chosen
            buf = ""
        elif k == "enter" and words and (is_a_path(buf.strip()) or not shown or words in WORDS):
            text, buf = buf.strip(), ""
            where = os.path.normpath(os.path.join(folder, os.path.expanduser(text)))
            if is_a_path(text) and os.path.isdir(where):
                go(where)
            elif is_a_path(text) and os.path.isfile(where):
                if choosing in ("file", "any"):
                    return where
                go(os.path.dirname(where))
                land = os.path.basename(where)
            elif is_a_path(text):
                ui.say(f"There's no file or folder called {text}.", bad=True)
            elif words == "back":
                return None
            elif words == "help":
                outside(ui.page, "Help for this folder", HELP)
            elif choosing or words in ("menu", "home", "exit", "quit"):
                ui.pending = text
                return None
            else:
                do(ui.handle_text, text)
        elif (k == "enter" or k == "right" and not buf) and picked:
            chosen = open_entry(picked)
            if chosen:
                return chosen
        elif k == "down":
            sel += 1
        elif k == "up" and sel <= 0:
            ui.look_up()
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
            j = y - top + scroll
            if what in ("up", "down"):
                sel = max(0, sel + (3 if what == "down" else -3))
            else:
                on = j if top <= y < top + fits and 0 <= j < len(shown) else None
                if what == "double" and aimed is not None and aimed < len(shown):
                    chosen = open_entry(entries[shown[aimed]])      # the line of the first click
                    if chosen:
                        return chosen
                elif on is not None:
                    sel = on
                if what in ("click", "right") and not (on is not None and what == "right" and entries[shown[on]][0] in many):
                    many = set()
                if what == "right" and not choosing:
                    wants = "line" if on is not None and entries[shown[on]][0] not in ("..", THIS) else "empty"
                aimed = on if what == "click" else None
        else:
            buf = ui.after_key(k, buf)
        while ui.pending:                               # typed on a file or a list that was open
            text = ui.pending.strip()
            if choosing or text.lower() in ("menu", "home", "exit", "quit"):
                return None
            ui.pending = None
            do(ui.handle_text, text)


# ---------- the jobs ----------

@action("files.open")
def open_(ui, target=None, **said):
    where = said.get("path") or target
    if where and os.path.isfile(absolute(where)):
        view(ui, absolute(where))
    elif where and not os.path.isdir(absolute(where)):
        ui.say(f"There's no folder {where}.", bad=True)
    else:
        open_folder(ui, where)


def runs(paths_changed, *cmds):
    """Steps that only ask for admin rights when these places need them. cmds: (command, undo) pairs."""
    root = needs_admin(*paths_changed)
    return [Run(c, undo=u, root=root) for c, u in cmds]


def careful(*paths):
    """Do these belong to the system or to somebody else? Then j++ asks first."""
    return needs_admin(*paths) or any(inside(p, c) for c in CAREFUL for p in paths)


def good_name(folder, old=None):
    def check(t):
        if "/" in t or t in (".", ".."):
            return "A name can't have a / in it."
        if t != old and os.path.lexists(os.path.join(folder, t)):
            return f"There's already something called {t} here."
        return None
    return check


@action("files.new")
def new_(ui, target=None, **said):
    new(ui, said.get("path") or target)


@guided("New file or folder", "What", "Name")
def _new(ui, w, target=None, **said):
    folder = getattr(ui, "folder", None) or os.path.expanduser("~")
    words = getattr(ui, "typed", "").lower()
    kind = w.pick("What", [("folder", "Folder"), ("file", "Text file, opened for writing"), ("empty", "Empty file")],
                  given="empty" if "empty" in words.split() and not said.get("kind") else said.get("kind") or "folder" if said.get("kind") or re.search(r"\bfolder\b|\bdirectory\b", words) else "file" if re.search(r"\bfile\b", words) else None)
    text = w.ask("Name", f"Name of the new {'file' if kind == 'empty' else kind}, in {folder}:", given=target,
                 check=lambda t: free_path(absolute(t)) if "/" in t else good_name(folder)(t))
    path = absolute(text) if "/" in text else os.path.join(folder, text)
    if kind == "file":
        edit(ui, path)
        return
    if kind == "empty":
        carry_out(ui, f"Make the empty file {path}?", runs([path], (f"touch -- {q(path)}", f"rm -f -- {q(path)}")), f"Made the empty file {path}.", ask=careful(path))
        return
    if carry_out(ui, f"Make the folder {path}?", runs([path], (f"mkdir -p -- {q(path)}", f"rmdir -- {q(path)}")),
                 f"Made the folder {path}.", ask=careful(path)):
        ui.folder = path if not os.path.isdir(folder) else folder


def new(ui, target=None, folder=None, kind=None):
    """folder: Ctrl+N on the folder screen makes something right there."""
    if folder:
        ui.folder = folder
    _new(ui, target, kind=kind)


def paste_into(ui, mode, src, folder):
    """Copy or move through the same careful steps as Ctrl+V."""
    old, ui.clip = ui.clip, (mode, [src])
    try:
        return paste(ui, folder)
    finally:
        ui.clip = old


def _carry(ui, w, mode, target, said):
    word = "Copy" if mode == "copy" else "Move"
    src = w.path("What", f"{word} which file or folder?", given=said.get("path") or target)
    to = said.get("to")
    if to and not os.path.isdir(absolute(to)) and os.path.isdir(os.path.dirname(absolute(to))):
        rename_to(ui, mode, src, absolute(to))              # "copy a.txt to b.txt"
        return
    folder = w.path("To which folder", "To which folder?", "folder", given=to)
    if mode == "move" and os.path.dirname(src) == folder:
        ui.say(f"{os.path.basename(src)} is already in {folder}. To give it another name, type: rename {src}")
        return
    paste_into(ui, mode, src, folder)


@action("files.copy")
@guided("Copy a file or folder", "What", "To which folder")
def copy(ui, w, target=None, **said):
    _carry(ui, w, "copy", target, said)


@action("files.move")
@guided("Move a file or folder", "What", "To which folder")
def move(ui, w, target=None, **said):
    _carry(ui, w, "move", target, said)


def rename_to(ui, mode, src, to):
    why = refusal(mode, src, os.path.dirname(to)) or free_path(to)
    if why:
        ui.say(why, bad=True)
        return False
    root = needs_root(mode, src, os.path.dirname(to))
    cmds, undo = plan(mode, src, os.path.dirname(to), os.path.basename(to))
    word = "Copied" if mode == "copy" else "Renamed" if os.path.dirname(src) == os.path.dirname(to) else "Moved"
    return carry_out(ui, f"{'Copy' if mode == 'copy' else 'Rename' if word == 'Renamed' else 'Move'} {os.path.basename(src)}?",
                     [Run(c, undo=undo if n == len(cmds) - 1 else None, root=root, timeout=None) for n, c in enumerate(cmds)],
                     f"{word} {src} to {to}.", ask=root or careful(src, to))


@action("files.rename")
@guided("Rename", "What", "New name")
def rename(ui, w, target=None, **said):
    src = w.path("What", "Rename which file or folder?", given=said.get("path") or target)
    folder, old = os.path.split(src)
    name = w.ask("New name", f"New name for {old}:", given=said.get("to") and os.path.basename(said["to"]),
                 check=lambda t: "That is its name already." if t == old else good_name(folder)(t))
    rename_to(ui, "move", src, os.path.join(folder, name))


# ---------- trash ----------

INFO = ".jpp-trash.json"


@action("files.trash")
@guided("Move to Trash", "What")
def trash(ui, w, target=None, **said):
    path = w.path("What", "Move which file or folder to the Trash?", given=said.get("path") or target)
    why = refusal("move", path, TRASH)
    if why:
        ui.say(why, bad=True)
        return
    if inside(path, "/var/log") and look(ui, "sh", "-c", f"find /proc/[0-9]*/fd -lname {q(path)} 2>/dev/null | head -1", root=True)[1].strip():
        ui.say(f"A program is still writing in {path}, so this would make no room. Type: clean up logs", bad=True)
        return
    name, folder = os.path.basename(path), os.path.dirname(path)
    root = needs_root("move", path, folder)
    ui.ready()
    os.makedirs(TRASH, mode=0o700, exist_ok=True)
    if os.lstat(path).st_dev != os.stat(TRASH).st_dev and os.path.isdir(path):
        ok, out = look(ui, "du", "-sxb", path, root=root, timeout=60)
        size = int(out.split()[0]) if ok and out[:1].isdigit() else 0
        if size > shutil.disk_usage(TRASH).free * 0.9:
            ui.say(f"The Trash is on another disk, and {system.gigabytes(size)} doesn't fit there.", bad=True)
            return
    bin_ = os.path.join(TRASH, f"{time.strftime('%Y%m%d-%H%M%S')}-{time.monotonic_ns() % 1000000}")
    note = json.dumps({"path": path, "time": time.time()})
    asks = root or careful(path) or os.path.isdir(path) and len(os.listdir(path) if os.access(path, os.R_OK) else [1]) > 0
    carry_out(ui, f"Move {name} to the Trash?", [
        Run(f"mkdir -p {q(bin_)} && printf %s {q(note)} > {q(os.path.join(bin_, INFO))}", root=False),
        Run(f"mv -T -- {q(path)} {q(os.path.join(bin_, name))}", undo=f"mv -T -- {q(os.path.join(bin_, name))} {q(path)}", root=root,
            timeout=None)], f"{path} is in the Trash.", [f"You can get it back with: undo, or later with: restore {name}"],
        ask=asks, undo_what=f"Put {path} back")


def trash_many(ui, paths):
    """Move several things to the Trash in one go."""
    why = next((w for w in (refusal("move", p, TRASH) for p in paths) if w), None)
    if why:
        ui.say(why, bad=True)
        return
    ui.ready()
    os.makedirs(TRASH, mode=0o700, exist_ok=True)
    steps = []
    for n, path in enumerate(paths):
        bin_ = os.path.join(TRASH, f"{time.strftime('%Y%m%d-%H%M%S')}-{time.monotonic_ns() % 1000000}-{n}")
        note, name = json.dumps({"path": path, "time": time.time()}), os.path.basename(path)
        steps += [Run(f"mkdir -p {q(bin_)} && printf %s {q(note)} > {q(os.path.join(bin_, INFO))}", root=False),
                  Run(f"mv -T -- {q(path)} {q(os.path.join(bin_, name))}", undo=f"mv -T -- {q(os.path.join(bin_, name))} {q(path)}",
                      root=needs_root("move", path, os.path.dirname(path)), timeout=None)]
    carry_out(ui, f"Move {len(paths)} things to the Trash?", steps, f"{len(paths)} things are in the Trash.",
              [" ".join(os.path.basename(p) for p in paths[:30]) + (S["dots"] if len(paths) > 30 else ""), "You can get them back with: undo"], undo_what=f"Put {len(paths)} things back")


def in_trash():
    """[(place in the trash, where it was, time)], newest first."""
    rows = []
    for stamp in os.listdir(TRASH) if os.path.isdir(TRASH) else []:
        home = os.path.join(TRASH, stamp)
        try:
            names = [n for n in os.listdir(home) if n not in (INFO, "replaced")]
            with open(os.path.join(home, INFO)) as f:
                info = json.load(f)
            rows += [(os.path.join(home, n), info["path"], info["time"]) for n in names]
        except (OSError, ValueError, KeyError):
            pass
        old = os.path.join(home, "replaced")                # what a paste replaced
        for n in os.listdir(old) if os.path.isdir(old) else []:
            rows.append((os.path.join(old, n), n + "  (was replaced)", os.stat(home).st_mtime))
    return sorted(rows, key=lambda r: -r[2])


def _trash_lines(rows):
    return lines_of([(os.path.basename(p), time.strftime("%d %b %H:%M", time.localtime(t)), f"was {where}") for p, where, t in rows])


def put_back(ui, row):
    where, was, _ = row
    was = was if was.startswith("/") else os.path.join(getattr(ui, "folder", None) or os.path.expanduser("~"), os.path.basename(where))
    folder, name = os.path.split(was)
    if not os.path.isdir(folder):
        folder = open_folder(ui, hint=f"{folder} isn't there any more. Choose another folder.", pick="folder")
        if not folder:
            return
    to = os.path.join(folder, free_name(folder, name))
    carry_out(ui, f"Put {name} back?", [Run(f"mv -T -- {q(where)} {q(to)}", undo=f"mv -T -- {q(to)} {q(where)}",
                                            root=needs_admin(folder) or needs_root("move", where, folder), timeout=None)],
              f"{to} is back.", ask=careful(to))


@action("trash.list")
def trash_list(ui, target=None):
    while True:
        rows = in_trash()
        if not rows:
            ui.say("The Trash is empty.")
            return
        try:
            i = ui.choose("Trash", _trash_lines(rows),
                          things=[Thing("trashed", os.path.basename(r[0]), row=r) for r in rows])
        except Again:
            continue
        if i is None:
            return
        name = os.path.basename(rows[i][0])
        menu(ui, name, [("Put it back", lambda: put_back(ui, rows[i])),
                        ("Look at it", lambda: open_(ui, rows[i][0])),
                        ("Delete it for good", lambda: delete_for_good(ui, rows[i][0]))], about=Thing("trashed", name, row=rows[i]))
        if ui.pending:
            return


def delete_for_good(ui, path):
    name = os.path.basename(path)
    carry_out(ui, f"Delete {name} for good?", [Run(f"rm -rf -- {q(path)}", root=needs_admin(path))], f"{name} is deleted.", level=2, name=name)


@action("trash.restore")
@guided("Put something back", "What")
def trash_restore(ui, w, target=None, **said):
    rows = in_trash()
    name = said.get("name") or target
    fits = [r for r in rows if name and name.lower() in os.path.basename(r[0]).lower()] or rows
    i = w.pick("What", list(zip(range(len(fits)), _trash_lines(fits))), given=0 if len(fits) == 1 and name else None,
               empty="The Trash is empty. For something from a backup, type: restore from backup")
    put_back(ui, fits[i])


def _empty(ui, rows, title, done):
    ok, out = look(ui, "du", "-cxsb", *[r[0] for r in rows], timeout=60)
    size = out.split()[-2] if ok else ""
    if carry_out(ui, title, [Run("rm -rf -- " + " ".join(q(r[0]) for r in rows), root=needs_admin(*[r[0] for r in rows]), timeout=None)],
              done, [f"{len(rows)} {'thing goes' if len(rows) == 1 else 'things go'} for good"
                     + (f", which gives back {system.gigabytes(int(size))}." if size.isdigit() else ".")], level=2, name="delete"):
        history.forget_undo([r[0] for r in rows])


@action("trash.old")
def trash_old(ui, target=None):
    rows = [r for r in in_trash() if time.time() - r[2] > 30 * 86400]
    if rows:
        _empty(ui, rows, "Delete what is older than 30 days?", "The old things in the Trash are deleted.")
    else:
        ui.say("Nothing in the Trash is older than 30 days.")


@action("trash.empty")
def trash_empty(ui, target=None):
    rows = in_trash()
    if rows:
        _empty(ui, rows, "Empty the Trash?", "The Trash is empty.")
    else:
        ui.say("The Trash is empty already.")


# ---------- finding ----------

SKIP = ["(", "-path", "/proc", "-o", "-path", "/sys", "-o", "-path", "/run", "-o", "-path", "/dev", ")", "-prune", "-o"]


def found_menu(ui, title, paths, texts=None, empty="Nothing found."):
    """A list of files. Picking one gives the things to do with it."""
    if not paths:
        ui.say(empty)
        return
    paths, texts = list(paths), list(texts or paths)
    thrown = [inside(p, TRASH) for p in paths]
    if all(thrown):
        texts = [t + "   (in the Trash)" for t in texts]
    else:                                                   # who looks for a file doesn't mean the Trash
        paths, texts = [p for p, x in zip(paths, thrown) if not x], [t for t, x in zip(texts, thrown) if not x]
    while paths and not ui.pending:
        try:
            i = ui.choose(title, texts, things=[file_thing(p) for p in paths])
        except Again:
            texts = [t for p, t in zip(paths, texts) if os.path.lexists(p)]
            paths = [p for p in paths if os.path.lexists(p)]
            continue
        if i is None:
            return
        path = paths[i]
        was = os.path.lexists(path)
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        menu(ui, path, [("Read it" if folder != path else "Open it", lambda: open_(ui, path)),
                        ("Open its folder", lambda: open_folder(ui, os.path.dirname(path))),
                        ("Details", lambda: details(ui, path)), ("Move it to the Trash", lambda: trash(ui, path))], about=file_thing(path))
        if was and not os.path.lexists(path):               # in the Trash now
            texts = [t for p, t in zip(paths, texts) if p != path]
            paths = [p for p in paths if p != path]


@action("files.find")
@guided("Find a file", "Name")
def find(ui, w, target=None, **said):
    word = w.ask("Name", "Part of the file's name:", given=said.get("name") or said.get("path") or target)
    if word.startswith("/") and os.path.lexists(word):
        open_(ui, word)
        return
    ui.say(f"Looking for {word}...")
    ok, out = look(ui, "find", "/", *SKIP, "-iname", word if "*" in word else f"*{word}*", "-print", timeout=60)
    paths = [ln for ln in out.splitlines() if ln.startswith("/")][:500]
    home = os.path.expanduser("~")
    paths.sort(key=lambda p: (not p.startswith(home), p.startswith(("/usr", "/var/lib")), p.count("/")))
    found_menu(ui, f"Files called {word}", paths, empty=f"No file or folder has {word} in its name"
               + (", in the folders you may open." if "denied" in out else "."))


@action("files.text")
@guided("Find text inside files", "Text", "In which folder")
def text_in(ui, w, target=None, **said):
    word = w.ask("Text", "Find which text?", given=said.get("name") or target)
    folder = w.path("In which folder", "In which folder?", "folder", given=said.get("path"))
    ui.say(f"Looking for {word}...")
    ok, out = look(ui, "grep", "-rIinsF", "-m", "3", "--exclude-dir=.git", "--", word, folder, timeout=90, root=needs_admin(folder, write=False))
    hits = [ln.split(":", 2) for ln in out.splitlines() if ln.count(":") > 1][:400]
    texts = [f"{os.path.relpath(p, folder)}  {n}  {t.strip()[:160]}" for p, n, t in hits]
    found_menu(ui, f"Files with {word}", [h[0] for h in hits], texts, empty=f"No text file in {folder} has {word} in it.")


@action("files.big")
def big(ui, target=None, **said):
    folder = absolute(said.get("path") or target or "/")
    ui.say("Looking for big files...")
    ok, out = look(ui, "find", folder, "-xdev", "-type", "f", "-size", "+10M", "-printf", r"%s\t%p\n", root=True, timeout=120)
    rows = sorted(((int(s), p) for s, p in (ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)), reverse=True)[:200]
    thrown = sum(s for s, p in rows if inside(p, TRASH))
    if thrown:
        ui.say(f"The Trash holds {system.gigabytes(thrown)} of big files. To get that room back, type: empty the trash")
    found_menu(ui, "Biggest files", [p for _, p in rows], lines_of([(system.gigabytes(s), p) for s, p in rows]),
               empty="No file is bigger than 10 MB.")


@action("files.recent")
def recent(ui, target=None, **said):
    folder = absolute(said.get("path") or target or "/")
    ui.say("Looking for changed files...")
    noise = [x for p in ("/var/log", "/var/lib", "/var/cache", "/tmp", "/var/tmp", "/root/.cache") if not inside(folder, p) for x in ("-path", p, "-o")][:-1]
    ok, out = look(ui, "find", folder, "-xdev", "(", *SKIP[1:-3], "-o", *noise, ")", "-prune", "-o", "-type", "f", "-mtime", "-1",
                   "-printf", r"%T@\t%p\n", root=needs_admin(folder, write=False) or folder == "/", timeout=120)
    rows = sorted(((float(t), p) for t, p in (ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)), reverse=True)[:300]
    found_menu(ui, "Changed in the last 24 hours", [p for _, p in rows],
               lines_of([(time.strftime("%H:%M", time.localtime(t)), p) for t, p in rows]),
               empty="No files were changed in the last 24 hours (logs and temporary files don't count).")


@action("disks.biggest")
def biggest(ui, target=None, **said):
    """Folder size: what takes the most room, one level at a time."""
    start = absolute(said.get("path") or target or "/")
    if not os.path.isdir(start):
        ui.say(f"There's no folder {start}.", bad=True)
        return
    folder, came = start, []
    while True:
        ui.say(f"Measuring {folder}. This can take a minute...")
        ok, out = look(ui, "du", "-axB1", "--max-depth=1", folder, root=True, timeout=600)
        ui.msg = ""
        rows = sorted(((int(s), p) for s, p in (ln.split("\t", 1) for ln in out.splitlines() if re.match(r"\d+\t/", ln))), reverse=True)
        whole = next((s for s, p in rows if p == folder), 0) or 1
        rows = [(s, p) for s, p in rows if p != folder and s > 4096][:200]
        if not rows:
            ui.say(f"{folder} is empty, or you may not look inside.")
            if not came:
                return
            folder = came.pop()
            continue
        texts = lines_of([(system.gigabytes(s), (S["full"] * max(1, round(20 * s / whole))).ljust(20),
                           (os.path.basename(p) or p) + ("/" if os.path.isdir(p) else "")) for s, p in rows])
        try:
            i = ui.choose(f"Size of {folder}", texts,
                          status=[(f"{folder} takes {system.gigabytes(whole)}", "ok")], things=[file_thing(p) for _, p in rows])
        except Again:
            continue
        typed = (ui.pending or "").strip()
        if i is None and re.match(r"(/|~|\.\.?(/|$))", typed) and os.path.isdir(os.path.join(folder, os.path.expanduser(typed))):
            ui.pending = None
            came.append(folder)
            folder = os.path.normpath(os.path.join(folder, os.path.expanduser(typed)))
        elif i is None:
            if ui.pending or not came:
                return
            folder = came.pop()
        elif os.path.isdir(rows[i][1]):
            came.append(folder)
            folder = rows[i][1]
        else:
            found_menu(ui, "File", [rows[i][1]], [texts[i]])


# ---------- reading and changing one file ----------

def service_of(path):
    """The program that uses this settings file, when j++ knows how to check it."""
    for name in configs.KNOWN:
        if path in configs.files_of(name):
            return name
    return None


def edit(ui, path):
    """Change a text file with a preview and undo. A new one is made when it isn't there."""
    from .actions import edit_settings
    if service_of(path):
        edit_settings(ui, path, os.path.basename(path), service_of(path))
        return
    old, locked = "", needs_admin(path)
    if os.path.lexists(path):
        ok, old = look(ui, "head", "-c", "2000000", path, root=needs_admin(path, write=False))
        if not ok:
            ui.fail(f"Couldn't read {path}", old)
            return
        if "\0" in old or "\ufffd" in old:
            view(ui, path)
            return
        if len(old) >= 2000000:
            ui.say(f"{path} is too big to edit here. It opens for reading with: less {path}", bad=True)
            return
    if not ui.may_change(f"edit {path}"):
        return
    folder = history.backup_dir()
    tmp = os.path.join(folder, os.path.basename(path))
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
        f.write(old)
    ui.interactive(f"{configs.free_editor()} {q(tmp)}", wait=False)
    with open(tmp) as f:
        text = f.read()
    shutil.rmtree(folder)
    if text == old:
        ui.say("No changes, so nothing was saved.")
        return
    carry_out(ui, f"Save {os.path.basename(path)}?", [Put(path, text, root=locked)], f"Saved {path}.",
              ask=bool(old) or careful(path))


DB_FILES = ("pg_hba.conf", "postgresql.conf", "my.cnf", "mariadb.cnf", "pg_ident.conf")


@action("files.edit")
@guided("Read or edit a file", "Which file", "What")
def edit_(ui, w, target=None, **said):
    path = w.path("Which file", "Which file?", "file", given=said.get("path") or target, check=lambda t: None)
    if path and not os.path.lexists(path) and os.path.basename(path) in DB_FILES:
        ACTIONS["db.file"](ui)
        return
    if path and not os.path.lexists(path):
        if w.yes("What", f"{os.path.basename(path)} isn't there yet: make it", "Stop"):
            edit(ui, path)
        return
    words = getattr(ui, "typed", "").lower()
    what = w.pick("What", [("read", "Read it"), ("edit", "Change it   (with a preview and undo)")],
                  given="read" if re.match(r"(read|show|see|view)\b", words) else "edit" if re.match(r"(edit|change)\b", words) else None)
    (view if what == "read" else edit)(ui, path)


@action("files.compare")
@guided("Compare two files", "First file", "Second file")
def compare(ui, w, target=None, **said):
    a = w.path("First file", "The first file?", given=said.get("path") or target)
    b = w.path("Second file", "The second file?", given=said.get("to"))
    code, out = ui.capture(["diff", "-ru", a, b], root=needs_admin(a, b, write=False), look=True)
    ui.page("Compare", "They are the same." if code == 0 else f"-  only in {a}\n+  only in {b}\n\n" + "\n".join(
        ln for ln in out.splitlines() if not ln.startswith(("--- ", "+++ "))), command=f"diff -ru {a} {b}")


@action("files.link")
@guided("Make a shortcut", "To what", "Where")
def link(ui, w, target=None, **said):
    to = w.path("To what", "A shortcut to which file or folder?", given=said.get("path") or target)
    where = w.ask("Where", "Path of the shortcut:", os.path.join(os.path.expanduser("~"), os.path.basename(to)),
                  given=said.get("to"), check=lambda t: free_path(absolute(t)))
    where = absolute(where)
    carry_out(ui, f"Make a shortcut to {to}?", runs([where], (f"ln -s -- {q(to)} {q(where)}", f"rm -f -- {q(where)}")),
              f"{where} opens {to} now.", ask=careful(where))


RIGHTS = {"7": "read, change and run", "6": "read and change", "5": "read and run", "4": "read", "3": "change and run", "2": "change",
          "1": "run", "0": "nothing"}


@action("files.details")
@guided("Details of a file", "Which file")
def details(ui, w, target=None, **said):
    path = w.path("Which file", "Which file or folder?", given=said.get("path") or target)
    ok, out = look(ui, "stat", "-c", r"%F|%s|%U|%G|%a|%Y|%W|%N", path, root=needs_admin(path, write=False))
    if not ok:
        ui.fail(f"Couldn't look at {path}", out)
        return
    kind, size, owner, group, mode, changed, born, name = out.strip().split("|", 7)
    folder = kind == "directory"
    if folder:
        ok, du = look(ui, "du", "-sxB1", path, root=needs_admin(path, write=False), timeout=60)
        size = du.split()[0] if ok and du[:1].isdigit() else size
    digits = mode.zfill(3)[-3:]
    say = RIGHTS if not folder else {k: v.replace("read and run", "open").replace(", change and run", ", add and delete")
                                     for k, v in RIGHTS.items()}
    ok, what = look(ui, "file", "-b", path) if system.have("file") else (False, "")
    rows = [("Path", path), ("Kind", "folder" if folder else what.strip()[:120] if ok else kind), ("Size", system.gigabytes(int(size))),
            ("Changed", time.strftime("%Y-%m-%d %H:%M", time.localtime(int(changed)))),
            ("Made", time.strftime("%Y-%m-%d %H:%M", time.localtime(int(born))) if born.isdigit() and born != "0" else "-"),
            ("Owner", f"{owner}: {say[digits[0]]}"), ("Group", f"{group}: {say[digits[1]]}"), ("Everybody else", say[digits[2]]),
            ("In Linux", mode)]
    if "->" in name:
        rows.insert(1, ("Shortcut to", os.path.realpath(path)))
    ok, pkg = look(ui, "dpkg-query", "-S", path)
    if ok:
        rows.append(("Comes with", pkg.split(":")[0]))
    ui.page(f"Details of {os.path.basename(path) or '/'}", table(rows), command=f"stat {path}")


# ---------- to other computers ----------

@action("files.send")
@guided("Copy to another server", "What", "Which server", "Login name", "To which folder")
def send(ui, w, target=None, **said):
    from . import servers
    src = w.path("What", "Copy which file or folder?", given=said.get("path") or target)
    known = [s["host"] for s in servers.load()]
    host = said.get("host")
    if known and not host:
        host = w.pick("Which server", [(h, h) for h in known] + [("", "Another server")])
    if not host:
        host = w.ask("Its address", "Address of the other server:", given=said.get("host"), check=is_host)
    user = w.ask("Login name", f"Your login name on {host}:", next((s["user"] for s in servers.load() if s["host"] == host), system.me()))
    folder = w.ask("To which folder", f"Folder on {host}:", ".")
    port = next((s.get("port", 22) for s in servers.load() if s["host"] == host), 22)
    cmd = f"scp -P {port} -r -- {q(src)} {q(f'{user}@{host}:{folder}')}"
    root = needs_admin(src, write=False)
    if ui.confirm(f"Copy {os.path.basename(src)} to {host}?", ["The other server may ask for your password there.", "", f"This runs: {cmd}"], 1):
        if ui.interactive(cmd, root=root) == 0:
            history.add(f"Copied {src} to {host}", cmd, root=root)
            ui.say(f"{os.path.basename(src)} is on {host} now.")
        else:
            ui.say(f"The copy to {host} didn't work. The reason was on the screen just now.", bad=True)


@action("files.download")
@guided("Get a file on your laptop", "Which file")
def download(ui, w, target=None, **said):
    path = w.path("Which file", "Which file or folder?", given=said.get("path") or target)
    me, folder = system.me(), os.path.isdir(path)
    address = (os.environ.get("SSH_CONNECTION", "").split() + ["", "", ""])[2] or \
        (system.run(["hostname", "-I"])[1].split() or ["ADDRESS"])[0]
    port = next((p for p in sorted(system.ssh_ports(), reverse=True)), 22)
    size = "" if folder else f" ({system.gigabytes(os.path.getsize(path))})" if os.path.exists(path) else ""
    r = "-r " if folder else ""
    lines = [f"{path}{size}", "", "## With a window, on Windows",
             "1. Install WinSCP (free) and open it.",
             f"2. Host name: {address}   Port: {port}   User name: {me}   and your usual password.",
             f"3. Open {os.path.dirname(path)} on the right side and drag {os.path.basename(path)} to the left.", "",
             "## With one command", "Type this on your laptop, not here. In PowerShell, or a terminal on Mac and Linux:",
             f"    scp {r}-P {port} {me}@{address}:{q(path)} .", "With the tools of PuTTY:",
             f"    pscp {r}-P {port} {me}@{address}:{q(path)} .", "",
             "## The other way, from your laptop to here", f"    scp -P {port} FILE {me}@{address}:"]
    if needs_admin(path, write=False):
        lines[1:1] = [f"You may not read this file as {me}. First let yourself in, with: let {me} read {path}"]
    ui.page("Get a file on your laptop", "\n".join(lines))


# ---------- zip and tar ----------

def _pack(ui, w, target, said, kind):
    src = w.path("What", "Which file or folder?", given=said.get("path") or target)
    folder, name = os.path.split(src)
    end = ".zip" if kind == "zip" else ".tar.gz"
    place = folder if not needs_admin(folder) else os.path.expanduser("~")
    to = os.path.join(place, free_name(place, name + end))
    if kind == "zip" and not need(ui, "zip", "The program zip makes the file.", "zip"):
        return
    root = needs_admin(src, write=False)
    make = f"cd {q(folder)} && zip -qry {q(to)} {q('./' + name)}" if kind == "zip" else f"tar -czf {q(to)} -C {q(folder)} -- {q(name)}"
    steps = [Run(make, undo=f"rm -f -- {q(to)}", root=root, timeout=None)]
    if root:
        steps.append(Run(f"chown {system.me()}: {q(to)}"))
    ui.say(f"Packing {name}...")
    if carry_out(ui, f"Pack {name}?", steps, f"Made {to}.", ask=root):
        ui.say(f"Made {to} ({system.gigabytes(os.path.getsize(to))}). Type undo to take it away.")


def pack_many(ui, paths):
    """One zip of several things in the same folder."""
    folder = os.path.dirname(paths[0])
    place = folder if not needs_admin(folder) else os.path.expanduser("~")
    to = os.path.join(place, free_name(place, (os.path.basename(folder) or "files") + ".zip"))
    if not need(ui, "zip", "The program zip makes the file.", "zip"):
        return
    root = needs_admin(*paths, write=False)
    ui.say(f"Packing {len(paths)} things...")
    if carry_out(ui, f"Pack {len(paths)} things?", [Run(f"cd {q(folder)} && zip -qry {q(to)} " + " ".join(q("./" + os.path.basename(p)) for p in paths), undo=f"rm -f -- {q(to)}", root=root, timeout=None),
                                                    *([Run(f"chown {system.me()}: {q(to)}")] if root else [])], f"Made {to}.", ask=root):
        ui.say(f"Made {to} ({system.gigabytes(os.path.getsize(to))}). Type undo to take it away.")


@action("zip.make")
@guided("Zip a folder or file", "What")
def zip_make(ui, w, target=None, **said):
    _pack(ui, w, target, said, "zip")


@action("zip.tar")
@guided("Make a .tar.gz", "What")
def tar_make(ui, w, target=None, **said):
    _pack(ui, w, target, said, "tar")


def packed(path):
    """What kind of packed file is this? "zip", "tar", "gz", "7z", "rar" or None."""
    try:
        if zipfile.is_zipfile(path):
            return "zip"
        if tarfile.is_tarfile(path):
            return "tar"
    except OSError:
        pass
    low = path.lower()
    return "tar" if re.search(r"\.(tar(\.\w+)?|tgz|tbz2?|txz)$", low) else "gz" if low.endswith((".gz", ".bz2", ".xz", ".zst")) else \
        low.rsplit(".", 1)[-1] if low.endswith((".zip", ".7z", ".rar")) else None


@action("zip.extract")
@guided("Extract", "Which file")
def extract(ui, w, target=None, **said):
    path = which_packed(w, target, said)
    folder = os.path.dirname(path)
    unpack(ui, path, folder if not needs_admin(folder) else os.path.expanduser("~"))


@action("zip.into")
@guided("Extract to another folder", "Which file", "To which folder")
def extract_to(ui, w, target=None, **said):
    path = which_packed(w, target, said)
    unpack(ui, path, w.path("To which folder", "Extract it in which folder? A new one is made when it isn't there.", "folder", given=said.get("to"),
                            check=lambda t: f"{t} is a file. Give a folder." if os.path.isfile(t) else None))


def which_packed(w, target, said):
    return w.path("Which file", "Extract which file?", "file", given=said.get("path") or target,
                  check=lambda t: there(t) or (None if packed(t) else "That isn't a zip, tar or other packed file."))


def unpack(ui, path, place):
    kind = packed(path)
    name = re.sub(r"\.(tar\.\w+|\w+)$", "", os.path.basename(path)) or "extracted"
    to = os.path.join(place, free_name(place, name))
    if kind in ("7z", "rar"):
        if not need(ui, "7zip" if kind == "7z" else "unar", f"This opens .{kind} files.", "7z" if kind == "7z" else "unar"):
            return
        cmd = f"7z x -y -o{q(to)} -- {q(path)}" if kind == "7z" else f"unar -D -o {q(to)} {q(path)}"
    elif kind == "zip":
        cmd = f"unzip -q {q(path)} -d {q(to)}" if system.have("unzip") else f"python3 -m zipfile -e {q(path)} {q(to)}"
    elif kind == "tar":
        cmd = f"mkdir -p {q(to)} && tar -xf {q(path)} -C {q(to)}"
    else:
        cmd = {".gz": "gzip", ".bz2": "bzip2", ".xz": "xz", ".zst": "zstd"}[os.path.splitext(path)[1].lower()] + f" -dc -- {q(path)} > {q(to)}"
    ui.say(f"Extracting {os.path.basename(path)}...")
    make = [] if os.path.isdir(place) else [Run(f"mkdir -p -- {q(place)}", undo=f"rmdir -- {q(place)}", root=needs_admin(place))]
    if carry_out(ui, f"Extract {os.path.basename(path)}?", make + [Run(cmd, undo=f"rm -rf -- {q(to)}", root=needs_admin(path, write=False) or needs_admin(place), timeout=None)],
                 f"Extracted to {to}.", ask=needs_admin(place)) and os.path.isdir(to):
        open_folder(ui, to)


@action("zip.look")
@guided("Look inside", "Which file")
def zip_look(ui, w, target=None, **said):
    path = w.path("Which file", "Look inside which file?", given=said.get("path") or target)
    kind = packed(path) if os.path.isfile(path) else None
    if not kind:
        open_(ui, path)
        return
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as z:
                rows = [(system.gigabytes(i.file_size), i.filename) for i in z.infolist()]
        elif kind == "tar":
            with tarfile.open(path) as t:
                rows = [(system.gigabytes(m.size), m.name + ("/" if m.isdir() else "")) for m in t]
        else:
            ui.say(f"j++ can't look inside a .{kind} file. Type: extract {path}")
            return
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError) as e:
        ui.say(f"{os.path.basename(path)} can't be read: {e}", bad=True)
        return
    ui.page(f"Inside {os.path.basename(path)}", table(rows) or "It is empty.")
