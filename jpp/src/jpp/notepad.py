"""The text window: a clean, light page to read and write text files, like Notepad or a word processor.

Text files, logs and reports open here. The text is saved exactly as it was typed, and what isn't changed stays as it was, also
line ends of Windows and letters that aren't UTF-8. Logs are only for reading: the times, the programs and the errors are set
apart with colours, the file itself isn't touched. A log can also be followed live.
"""
import base64
import bisect
import curses
import gzip
import bz2
import lzma
import os
import re
import shlex
import subprocess
import sys
import time

from . import loglines, system
from .loglines import fold, widths
from .theme import S, asc
from .trail import quote
from .ui import Here, Place, clean, pointer, shorten

BIG = 8_000_000                 # bytes. A bigger file shows its end or its start, and can't be changed here
KEPT = 20_000                   # lines of a live log

HELP = """This is the text window of j++. It works like Notepad.

Click: puts the pointer there. Drag: marks a piece of text. A double click marks a word.
The right button shows Undo, Cut, Copy, Paste, Delete and Select all.
Mouse wheel, arrows, PgUp, PgDn, Home and End: move through the text. Ctrl+Home and Ctrl+End: the start and the end.

Ctrl+S: save.  Ctrl+N: new text.  Ctrl+O: open another file.
Ctrl+Z: undo, one step at a time.  Ctrl+Y: do it again.
Ctrl+X, Ctrl+C, Ctrl+V: cut, copy, paste.  Ctrl+A: marks all of the text.
Ctrl+F: find.  Ctrl+H or Ctrl+R: replace.
Ctrl+W: long lines go on in the next row, or not.
Esc: close. What isn't saved yet can be saved then.

Finding: type the word between the quotes. "fail" finds only the word fail, not failed. Without the quotes it also finds failed.
All of the text stays there, and the page goes to the word. When it is there more than once, two small arrows show up: click them,
or press the arrow keys up and down. The word stays in the line until you take it out with Backspace.

A log or a report is for reading: errors have a red mark in the margin, warnings a yellow one.
To change one, use "Save as" and work on the copy.

From your own computer into this window: in PuTTY hold Shift and press the right mouse button, in other programs Ctrl+Shift+V.
What is copied here also goes to your own computer when your program allows that. PuTTY doesn't: hold Shift and drag there."""


def pattern(word, exact):
    """What finds this word. exact: only the word itself, so "fail" isn't found in "failed". Capitals don't matter."""
    if not word:
        return None
    found = re.escape(word)
    if exact:
        found = (r"(?<!\w)" if re.match(r"\w", word) else "") + found + (r"(?!\w)" if re.search(r"\w$", word) else "")
    return re.compile(found, re.I)


class Note:
    """A text and where somebody is in it. Places are (line, letter). Every change can be taken back."""

    def __init__(self, text=""):
        self.eol = "\r\n" if text.count("\n") and text.count("\r\n") == text.count("\n") else "\n"
        self.lines = text.split(self.eol)
        self.at, self.mark = (0, 0), None                   # the pointer, and where the marked piece starts
        self.done, self.undone, self.saved, self.count = [], [], 0, 0

    def text(self):
        return self.eol.join(self.lines)

    @property
    def state(self):
        return self.done[-1]["id"] if self.done else 0

    @property
    def changed(self):
        return self.state != self.saved

    def get(self, a, b):
        if a[0] == b[0]:
            return self.lines[a[0]][a[1]:b[1]]
        return "\n".join([self.lines[a[0]][a[1]:], *self.lines[a[0] + 1:b[0]], self.lines[b[0]][:b[1]]])

    def _swap(self, a, b, new):
        """Other text in place of what stands from a to b. Gives back where it ends."""
        parts = new.split("\n")
        head, tail = self.lines[a[0]][:a[1]], self.lines[b[0]][b[1]:]
        parts[0] = head + parts[0]
        end = a[0] + len(parts) - 1, len(parts[-1])
        parts[-1] += tail
        self.lines[a[0]:b[0] + 1] = parts
        return end

    def change(self, a, b, new, kind=""):
        """Put new in place of a..b. Letters typed one after the other are one step for undo."""
        old, last, now = self.get(a, b), self.done[-1] if self.done else None, time.monotonic()
        end = self._swap(a, b, new)
        joins = last and last["kind"] == kind and self.state != self.saved and now - last["time"] < 2 and not self.undone
        self.undone.clear()
        if joins and kind == "type" and a == b == last["end"] and "\n" not in new and not (new.isspace() and not last["space"]):
            last.update(end=end, time=now, space=new.isspace())
        elif joins and kind == "erase" and b == last["a"]:
            last.update(a=a, end=a, old=old + last["old"], time=now)
        else:
            self.count += 1
            self.done.append(dict(id=self.count, a=a, end=end, old=old, was=self.at, kind=kind, time=now, space=new.isspace()))
        self.at, self.mark = end, None

    def _back(self, source, target):
        if not source:
            return False
        op = source.pop()
        now = self.get(op["a"], op["end"])
        end = self._swap(op["a"], op["end"], op["old"])
        target.append(dict(op, end=end, old=now, time=0, kind=""))
        self.at, self.mark = end, None
        return True

    def undo(self):
        return self._back(self.done, self.undone)

    def redo(self):
        return self._back(self.undone, self.done)

    def marked(self):
        """(from, to) of the marked piece, or None."""
        return None if self.mark is None or self.mark == self.at else tuple(sorted((self.mark, self.at)))

    def word_at(self, at):
        line = self.lines[at[0]]
        for m in re.finditer(r"[\w.@/~-]+|[^\w\s]+|\s+", line):
            if m.start() <= at[1] < m.end():
                return (at[0], m.start()), (at[0], m.end())
        return (at[0], len(line)), (at[0], len(line))

    def step(self, at, by):
        """One letter on or back, across the ends of lines."""
        row, col = at
        if by > 0:
            return (row, col + 1) if col < len(self.lines[row]) else (row + 1, 0) if row + 1 < len(self.lines) else at
        return (row, col - 1) if col else (row - 1, len(self.lines[row - 1])) if row else at

    def jump(self, at, by):
        """To the next or the last word."""
        row, col = at
        starts = [m.start() for m in re.finditer(r"\S+", self.lines[row])]
        found = [c for c in starts if c > col] if by > 0 else [c for c in starts if c < col][::-1]
        return (row, found[0]) if found else (row, len(self.lines[row])) if by > 0 and col < len(self.lines[row]) else (row, 0) if by < 0 and col else self.step(at, by)


# ---------- reading a file ----------

class Loaded:
    def __init__(self, path, text="", size=0, when=0, why="", part="", exact=True):
        self.path, self.text, self.size, self.when, self.why, self.part, self.exact = path, text, size, when, why, part, exact


def load(ui, path, end=True):
    """Read a file for the text window. Gives None after it said what is wrong. end: of a big file, take its end."""
    name, opener = os.path.basename(path), {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}.get(os.path.splitext(path)[1].lower())
    part = ""
    try:
        st = os.stat(path)
        size, when = st.st_size, st.st_mtime
        with (opener or open)(path, "rb") as f:
            if opener:
                data = f.read(BIG + 1)
                if len(data) > BIG:
                    data, part = data[:BIG], "start"
            else:
                if size > BIG:
                    part = "end" if end else "start"
                    f.seek(size - BIG if end else 0)
                data = f.read(BIG)
    except PermissionError:
        code, out = ui.capture(["stat", "-L", "-c", "%s %Y", path], root=True, look=True)
        if code != 0:
            ui.fail(f"Couldn't open {path}", out)
            return None
        size, when = map(int, out.split()[:2])
        part = ("end" if end else "start") if size > BIG or opener else ""
        inner = {".gz": "gzip -dc", ".bz2": "bzip2 -dc", ".xz": "xz -dc"}.get(os.path.splitext(path)[1].lower(), "cat") + " -- " + shlex.quote(path)
        inner += f" | {'tail' if end and not opener else 'head'} -c {BIG}" if part else ""
        code, out = ui.capture(["sh", "-c", inner + " | base64 -w0"], root=True, look=True, timeout=120)
        try:
            data = base64.b64decode(out, validate=True)
        except ValueError:
            ui.fail(f"Couldn't open {path}", out)
            return None
        part = part if len(data) >= BIG else ""
    except (OSError, EOFError, lzma.LZMAError) as e:
        ui.say(f"Couldn't open {path}: {getattr(e, 'strerror', None) or e}", bad=True)
        return None
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):              # made by Notepad as "Unicode"
        return Loaded(path, data.decode("utf-16", "replace").replace("\r\n", "\n"), size, when, "It isn't UTF-8, so it is only for reading here.", exact=False)
    if b"\0" in data[:8000]:
        code, kind = system.run(["file", "-b", path])
        ui.say(f"{name} isn't text" + (f": {kind.strip()[:100]}" if code == 0 else "") + f" ({system.gigabytes(size)}).")
        return None
    if part == "end":
        data = data[data.find(b"\n") + 1:]
    text = data.decode("utf-8", "surrogateescape")
    why = f"It is {system.gigabytes(size)}, so only its {part} is shown, for reading." if part else "It is packed, so it is only for reading." if opener else ""
    return Loaded(path, text, size, when, why, part)


def for_reading(path):
    """Files that programs write in: a change here would only be lost."""
    real = os.path.realpath(path)
    return real.startswith(("/var/log/", os.path.expanduser("~/jpp-reports/"))) or bool(re.search(r"\.log(\.\d+)?$", real))


# ---------- the window ----------

class Window:
    """title: a name when there is no file. save(text): writes it, and says True when that worked. why: why it is only for reading.
    feed: a command whose lines come in at the end, for a live log."""

    def __init__(self, ui, note, path=None, title="", why="", save=None, size=None, when=None, find="", line=None, feed=None, folder=None, log=None):
        self.ui, self.note, self.path, self.title, self.why = ui, note, path, title or (os.path.basename(path) if path else "New text"), why
        self.saver, self.size, self.when, self.trail = save, size, when, None
        self.seek, self.found, self.fresh = pattern(find, False), (None, []), 0             # what is lit up in the text, where it stands
        self.sought, self.col, self.looking, self.inbox = '""', 1, False, False             # the find line: its text, the pointer in it, is it there
        self.origin, self.field = (0, 0), (0, 0)
        self.folder = folder or (os.path.dirname(path) if path else getattr(ui, "folder", None) or os.path.expanduser("~"))
        self.log = loglines.is_log(path or title, note.lines) if log is None else log
        self.wrap, self.top, self.left, self.wish = True, (0, 0), 0, None
        self.feed, self.held, self.rest, self.rows, self.box = feed, False, b"", [], (0, 0, 1, 1)
        self.view, self.tw, self.drag, self.away = 1, 40, False, False
        self.layouts, self.child = {}, None
        self.settings = bool(re.search(r"\.(conf|cfg|cnf|ini|sh|bash|py|yml|yaml|toml|service|timer|socket|rules|env|list|sources|htaccess|gitignore)$|^/etc/", path or ""))
        if line:
            note.at = (max(0, min(line, len(note.lines)) - 1), 0)
        elif find:
            self.sought = f'"{find}"' if any(pattern(find, True).search(ln) for ln in note.lines) else find
            self.next()
        elif self.why and self.log and not feed and size is not None:
            note.at = (max(0, len(note.lines) - 1), 0)      # the newest lines of a log stand at its end
        if feed:
            self.away = False

    # ---------- where things stand ----------
    def indent(self, n):
        """The lines of a log go on under their text, not under the time."""
        if not self.log and not loglines.TIME.match(self.note.lines[n]):
            return 0
        return min(loglines.read(self.note.lines[n], self.log).message, self.tw // 3)

    def pieces(self, n):
        line = self.note.lines[n]
        if not self.wrap:
            return [(0, len(line))]
        key = line, self.tw
        if key not in self.layouts:
            if len(self.layouts) > 5000:
                self.layouts.clear()
            self.layouts[key] = fold(line, self.tw, self.indent(n))
        return self.layouts[key]

    def where(self, at):
        """(line, which of its pieces, how far to the right) of a place in the text."""
        n, col = at
        pieces = self.pieces(n)
        p = next((i for i, (a, b) in enumerate(pieces) if a <= col < b), len(pieces) - 1)
        wide = widths(self.note.lines[n])
        a = pieces[p][0]
        x = col - a if wide is None else sum(wide[a:col])
        return n, p, x + (self.indent(n) if p else 0)

    def place(self, n, p, x):
        """The place in the text at this spot of the screen."""
        n = max(0, min(n, len(self.note.lines) - 1))
        pieces = self.pieces(n)
        p = max(0, min(p, len(pieces) - 1))
        a, b = pieces[p]
        x -= self.indent(n) if p else 0
        wide = widths(self.note.lines[n])
        if wide is None:
            col = a + max(0, x)
        else:
            col = a
            while col < b and x >= wide[col] and (x > 0 or not wide[col]):
                x -= wide[col]
                col += 1
        return n, min(col, b if p == len(pieces) - 1 else max(a, b - 1))

    def shift(self, row, by):
        """A row on the screen, so many rows further down or up."""
        n, p = row
        while by > 0:
            left = len(self.pieces(n)) - 1 - p
            if by <= left:
                return n, p + by
            if n + 1 >= len(self.note.lines):
                return n, len(self.pieces(n)) - 1
            by, n, p = by - left - 1, n + 1, 0
        while by < 0:
            if -by <= p:
                return n, p + by
            if not n:
                return 0, 0
            by += p + 1
            n -= 1
            p = len(self.pieces(n)) - 1
        return n, p

    def last_top(self):
        """The row at the top when the end of the text is at the bottom."""
        last = len(self.note.lines) - 1
        return self.shift((last, len(self.pieces(last)) - 1), 1 - self.view)

    def show_pointer(self):
        n, p, x = self.where(self.note.at)
        if (n, p) < self.top:
            self.top = n, p
        elif (n, p) >= self.shift(self.top, self.view - 1) and (n, p) != self.shift(self.top, self.view - 1):
            self.top = self.shift((n, p), 1 - self.view)
        if self.wrap:
            self.left = 0
        elif x < self.left or x >= self.left + self.tw:
            self.left = max(0, x - self.tw // 2)

    def scroll(self, by):
        self.top = min(self.shift(self.top, by), self.last_top())
        self.away = self.top < self.last_top()              # a live log stays where somebody reads it

    # ---------- drawing ----------
    def measure(self):
        H, W = self.ui.scr.getmaxyx()
        paper = min(W - 2, 132)
        margin = 4 if paper >= 100 else 3 if paper >= 64 else 2
        tw = paper - 2 * margin - 1
        air = 1 if H >= 24 else 0
        above = 1 if self.looking else air
        if tw != self.tw:
            self.tw = tw
            self.layouts.clear()
            self.top = self.top[0], min(self.top[1], len(self.pieces(min(self.top[0], len(self.note.lines) - 1))) - 1)
        self.view = max(1, H - 5 - air - above)
        self.box = 3 + above, (W - paper) // 2 + margin, paper, margin
        return H, W

    def buttons(self):
        """[(text, key, on)]"""
        found = [(f"{S['back']} Back", "esc", True)]
        if self.feed:
            return found + [("Go on" if self.held else "Hold", "hold", self.held), ("Find", "^f", self.looking), ("Copy", "^c", False), ("Save as", "saveas", False)]
        if self.why:
            return found + [("Find", "^f", self.looking), ("Copy", "^c", False), ("Save as", "saveas", False), ("Open", "^o", False), ("Wrap", "^w", self.wrap)]
        if self.saver and not self.path:                    # one text that belongs to a job, no file of its own
            return found + [("Save", "^s", self.note.changed), ("Undo", "^z", False), ("Find", "^f", self.looking), ("Replace", "^h", False), ("Wrap", "^w", self.wrap)]
        return found + [("New", "^n", False), ("Open", "^o", False), ("Save", "^s", self.note.changed), ("Save as", "saveas", False), ("Undo", "^z", False),
                        ("Find", "^f", self.looking), ("Replace", "^h", False), ("Wrap", "^w", self.wrap)]

    def crumbs(self):
        here = self.trail or self.ui.where()
        return here if len(here) > 1 and here[-1] == self.title else here + [self.title]

    def row_attrs(self, n, a, b, marked):
        """The colour of each letter of a piece."""
        at, line = self.ui.at, self.note.lines[n]
        tones = {"time": ("ink_soft", False), "name": ("ink_name", True), "faint": ("ink_soft", False), "strong": ("ink", True), "bad": ("ink_red", True), "warn": ("ink_yellow", True), "good": ("ink_green", False)}
        base, look = ("ink", False), []
        found = loglines.read(line, True) if self.log else loglines.read(line, False) if line[:1] in "[0123456789JFMASONDTWS" else None
        if found and (found.starts or self.log):
            look = found.spans
        elif self.settings and re.match(r"\s*([#;]|//|--)", line):
            base = "ink_soft", False
        elif re.match(r"(#{1,4} |={3,}|-{3,})", line):
            base = "ink", True
        elif line.startswith("$ "):
            base = "ink_soft", False
        attrs = [base] * (b - a)
        for x, y, what, bold in look:
            for i in range(max(x, a), min(y, b)):
                attrs[i - a] = tones[what][0], bold or tones[what][1]
        grounds = ["paper"] * (b - a)
        if self.seek:
            for m in self.seek.finditer(line, 0, b + 200):
                for i in range(max(m.start(), a), min(m.end(), b)):
                    grounds[i - a] = "yellow"
        if marked and marked[0][0] <= n <= marked[1][0]:
            x = marked[0][1] if n == marked[0][0] else 0
            y = marked[1][1] if n == marked[1][0] else len(line)
            for i in range(max(x, a), min(y, b)):
                grounds[i - a] = "mark"
        return [at("dark" if g == "yellow" else tone, "orange" if g == "yellow" else g, bold) for (tone, bold), g in zip(attrs, grounds)]

    def paint(self):
        ui, note = self.ui, self.note
        if ui.hushed:
            return
        ui.soon()
        H, W = self.measure()
        ui.scr.erase()
        ui.hot, ui.left = [], 1
        first, x0, paper, margin = self.box
        left = x0 - margin
        ui.draw_row(0, ui.path(self.crumbs(), W - 2, ui.corner(), "orange"), 1)
        ui.hot += [(0, 1 + a, 1 + b, ("place", to)) for a, b, to in ui.spots]
        facts = [system.gigabytes(self.size) if self.size is not None else "", time.strftime("%d %b %Y %H:%M", time.localtime(self.when)) if self.when else ""]
        facts = "   ".join(f for f in facts if f) or ("live" if self.feed else "not saved yet" if not self.saver and not self.why else "")
        name = shorten(clean(self.title), paper - len(facts) - 8)
        ui.draw_row(1, [(f" {S['text']} ", ui.at("dark", "orange", True)), (f" {name}", ui.at("white", "chip", True)), (f" {S['on']}" if note.changed and not self.why else "", ui.at("orange", "chip", True)),
                        ((facts + " ").rjust(paper - 4 - len(name) - (len(S["on"]) + 1 if note.changed and not self.why else 0)), ui.at("soft", "chip"))], left)
        ui.draw_row(2, ui.tool_row(self.buttons(), paper, 2, left), left)
        blank, plain = ui.at("ink", "paper"), " " * paper
        for y in range(3, H - 2):
            ui.put(y, left, plain, blank)
        if self.looking:
            self.paint_find(3, left, paper)
        self.top = min(self.top, (len(note.lines) - 1, 10 ** 9))
        self.top = self.top[0], min(self.top[1], len(self.pieces(self.top[0])) - 1)
        self.rows, (n, p), marked = [], self.top, note.marked()
        while len(self.rows) < self.view and n < len(note.lines):
            self.rows.append((n, p))
            p += 1
            if p >= len(self.pieces(n)):
                n, p = n + 1, 0
        whole = len(note.lines)
        more = self.top != (0, 0) or n < whole
        for y, (n, p) in enumerate(self.rows):
            self.paint_row(first + y, x0, n, p, marked, margin)
        if self.feed and note.lines == [""]:
            ui.put(first, x0, "Nothing yet. New lines show up here by themselves.", ui.at("ink_soft", "paper"))
        if more:
            size = max(1, self.view * self.view // max(whole, self.view + 1))
            top = round(self.top[0] * (self.view - size) / max(1, self.last_top()[0])) if self.last_top()[0] else 0
            for y in range(self.view):
                on = min(top, self.view - size) <= y < min(top, self.view - size) + size
                ui.put(first + y, left + paper - 1, S["full"] if on else S["v"], ui.at("ink_soft", "paper"))
        self.paint_foot(H, W, left, paper)
        try:
            n, p, x = self.where(note.at)
            y = self.rows.index((n, p)) if (n, p) in self.rows else None
            inside = y is not None and 0 <= x - self.left <= self.tw + 1
            pointer(1 if inside and not self.why and not self.feed else 0)
            if self.inbox:
                pointer(1)
                ui.scr.move(3, self.field[0] + self.col - self.field[1])
            elif inside:
                ui.scr.move(first + y, x0 + x - self.left)
        except curses.error:
            pass
        ui.scr.refresh()

    def paint_row(self, y, x0, n, p, marked, margin):
        ui, line = self.ui, self.note.lines[n]
        a, b = self.pieces(n)[p]
        if not p:
            level = loglines.read(line, self.log).level if self.log or line[:1] in "[0123456789JFMASONDTWS" and line else ""
            if level:
                ui.put(y, x0 - margin + 1, S["on"], ui.at("ink_red" if level == "bad" else "ink_yellow", "paper", True))
        wide, attrs = widths(line), self.row_attrs(n, a, b, marked)
        x, run, look, start = (self.indent(n) if p else 0) - self.left, "", None, 0
        for i in range(a, b):
            w = 1 if wide is None else wide[i]
            if x >= self.tw + 1:
                break
            if w and x >= 0:
                ch = line[i]
                ch = " " * w if ch == "\t" else asc(ch) if ch.isprintable() and not "\ud800" <= ch <= "\udfff" else "?"
                if attrs[i - a] != look:
                    if run:
                        ui.put(y, x0 + start, run, look)
                    run, look, start = "", attrs[i - a], x
                run += ch
            x += w
        if run:
            ui.put(y, x0 + start, run, look)
        if marked and b == len(line) and marked[0] <= (n, b) < marked[1] and 0 <= x <= self.tw:         # the end of the line is marked too
            ui.put(y, x0 + x, " ", ui.at("ink", "mark"))
        if not self.wrap and x > self.tw:
            ui.put(y, x0 + self.tw, S["play"], ui.at("ink_soft", "paper"))

    def paint_foot(self, H, W, left, paper):
        ui, note = self.ui, self.note
        n, col = note.at
        marked = note.marked() if not self.looking else None
        right = f"{len(note.get(*marked))} letters marked" if marked else f"Line {n + 1} of {len(note.lines)}" + ("" if self.why or self.feed else f", letter {col + 1}")
        text, tone = clean(ui.msg), "red" if ui.msg_bad else "white"
        if not text:
            text, tone = self.why or "", "soft"
        text = shorten(text, paper - len(right) - 3) if text else ""
        ui.draw_row(H - 2, [(text, ui.at(tone, bold=tone == "red")), (right.rjust(paper - len(text)), ui.at("faint"))], left)
        keys = [("^F", "find"), ("PgUp PgDn", "page"), ("^C", "copy"), ("F1", "help"), ("Esc", "back")] if self.why or self.feed else \
            [("^S", "save"), ("^Z", "undo"), ("^X", "cut"), ("^C", "copy"), ("^V", "paste"), ("^F", "find"), ("^H", "replace"), ("F1", "help"), ("Esc", "back")]
        col = left
        stands = {"^S": "^s", "^Z": "^z", "^X": "^x", "^C": "^c", "^V": "^v", "^F": "^f", "^H": "^h", "F1": "f1", "Esc": "esc", "PgUp PgDn": "pgdn"}
        does = None
        for i, (words, _) in enumerate(ui.caps(keys, paper)):
            does = stands.get(words.strip()) if i % 2 == 0 else does
            ui.hot.append((H - 1, col, col + len(words), ("key", does)))
            col += len(words)
        ui.draw_row(H - 1, ui.caps(keys, paper), left)

    # ---------- finding ----------
    def places(self):
        """Every place with the word: (line, from, to)."""
        note = self.note
        if not self.seek:
            return []
        last = note.done[-1] if note.done else {}
        key = self.seek, note.state, note.count, last.get("a"), last.get("end"), self.fresh
        if key != self.found[0]:
            hits = []
            for n, line in enumerate(note.lines):
                hits += [(n, m.start(), m.end()) for m in self.seek.finditer(line)]
                if len(hits) > 99_999:
                    break
            self.found = key, hits
        return self.found[1]

    def which(self):
        """The number of the place that is marked now, or None."""
        marked = self.note.marked()
        hit = (marked[0][0], marked[0][1], marked[1][1]) if marked and marked[0][0] == marked[1][0] else None
        hits = self.places()
        i = bisect.bisect_left(hits, hit) if hit else len(hits)
        return i if i < len(hits) and hits[i] == hit else None

    def go_to(self, hit):
        n, a, b = hit
        self.note.mark, self.note.at = (n, a), (n, b)
        self.reveal((n, a))

    def next(self, by=1):
        """On to the next place with the word, and from the end on from the start."""
        hits, note = self.places(), self.note
        if not hits:
            return False
        a, b = note.marked() or (note.at, note.at)
        if by > 0:
            i = bisect.bisect_left(hits, (*b, 0)) % len(hits)
        else:
            i = bisect.bisect_left(hits, (*a, 0)) - 1
        self.go_to(hits[i])
        return True

    def reveal(self, at):
        """Move the text so that this place can be seen, with the lines around it."""
        self.measure()
        n, p, x = self.where(at)
        if not self.top <= (n, p) <= self.shift(self.top, self.view - 2):
            self.top = max((0, 0), min(self.shift((n, p), -(self.view // 3)), self.last_top()))
        if not self.wrap and not self.left <= x < self.left + self.tw - 12:
            self.left = max(0, x - self.tw // 2)
        self.away = True

    def aim(self):
        """What stands in the find line changed: go to the first place from where somebody was."""
        word = re.fullmatch('"(.*)"', self.sought)
        self.seek = pattern(word[1] if word else re.sub('^"|"$', "", self.sought), bool(word))
        hits = self.places()
        if hits:
            self.go_to(hits[bisect.bisect_left(hits, (*self.origin, 0)) % len(hits)])
        else:
            self.note.at, self.note.mark = self.origin, None

    def find(self):
        """Ctrl+F: the find line, with the quotes in it and the pointer between them. What was typed there stays."""
        marked = self.note.marked()
        self.origin = (marked[0] if marked else self.note.at) if not self.away or not (self.why or self.feed) else self.top_line()
        text = self.note.get(*marked) if marked and marked[0][0] == marked[1][0] else ""
        if self.sought == '""' and text.strip() and len(text) < 60 and text.isprintable():
            self.sought = f'"{text}"'
        self.looking = self.inbox = True
        self.col = max(1, len(self.sought) - 1) if self.sought.endswith('"') else len(self.sought)
        self.aim()

    def top_line(self):
        marked = self.note.marked()
        end = self.shift(self.top, self.view - 1)
        return marked[0] if marked and self.top[0] <= marked[0][0] <= end[0] else (self.top[0], 0)

    def close_find(self):
        note = self.note
        if note.marked() and self.which() is not None:
            note.at, note.mark = note.marked()[0], None
        self.looking = self.inbox = False
        self.seek = None

    def in_find(self, k):
        """A key for the find line. False: it is for the page."""
        ui, old = self.ui, self.sought
        i = self.col
        if k in ("up", "down"):
            if len(self.places()) > 1:
                self.next(1 if k == "down" else -1)
        elif k in ("left", "right", "home", "end"):
            self.col = {"left": max(0, i - 1), "right": min(len(old), i + 1), "home": 0, "end": len(old)}[k]
        elif k == "backspace":
            if old == '""' and i == 1:
                self.sought, self.col = "", 0
            elif i:
                self.sought, self.col = old[:i - 1] + old[i:], i - 1
        elif k == "pasted" or len(k) == 1 and (k.isprintable() or ord(k) > 127):
            new = ui.pasted.strip("\r\n").split("\n")[0].rstrip("\r").replace("\t", " ") if k == "pasted" else k
            if k == '"' and old[i:i + 1] == '"':              # the quote is there already
                self.col = i + 1
            else:
                self.sought, self.col = old[:i] + new + old[i:], i + len(new)
        elif k in ("enter", "tab", "delete", "^a", "^z", "^y", "^x", "^v") or k.startswith("s-"):
            pass                                            # nothing moves and nothing goes away by itself
        else:
            return False
        if self.sought != old:
            self.aim()
        return True

    def paint_find(self, y, left, paper):
        """The find line: the word, how many there are, and two small arrows when there is more than one."""
        ui, hits = self.ui, self.places()
        n = self.which()
        many = f"{len(hits)}+" if len(hits) > 99_999 else str(len(hits))
        found = "" if not self.seek else "not found" if not hits else "1 place" if len(hits) == 1 else f"{n + 1} of {many}" if n is not None else f"{many} places"
        arrows = [(f" {S['above']} ", "find-up"), (f" {S['below']} ", "find-down")] if len(hits) > 1 else []
        close = "  x "
        room = max(8, paper - 7 - len(found) - 3 - 8 - len(close))
        start = max(0, self.col - room + 1)
        shown = asc(clean(self.sought)[start:start + room])
        ui.put(y, left, " " * paper, ui.at("ink", "chip"))
        ui.put(y, left, " Find ", ui.at("orange", "chip", True))
        ui.put(y, left + 6, " " + shown.ljust(room), ui.at("white", bold=True))
        ui.hot.append((y, left + 6, left + 7 + room, ("key", "find-box")))
        self.field = left + 7, start
        x = left + 7 + room + 2
        ui.put(y, x, found, ui.at("red" if found == "not found" else "text", "chip"))
        x = left + paper - len(close) - 7
        for words, key in arrows:
            ui.put(y, x, words, ui.at("dark", "orange", True))
            ui.hot.append((y, x, x + len(words), ("key", key)))
            x += len(words) + 1
        x = left + paper - len(close)
        ui.put(y, x, close, ui.at("soft", "chip"))
        ui.hot.append((y, x, x + len(close), ("key", "find-close")))

    def ask(self, question, default=""):
        """A question in the box at the bottom, with the text behind it."""
        return self.outside(self.ui.ask, question, default)

    def choose(self, title, lines, **more):
        return self.outside(self.ui.choose, title, lines, **more)

    def follow(self, on):
        self.ui.follow_mouse(on)
        try:
            os.write(sys.__stdout__.fileno(), b"\x1b[?2004h" if on else b"\x1b[?2004l")
        except (OSError, ValueError, AttributeError):
            pass

    def replace(self):
        note, ui = self.note, self.ui
        word = self.ask("Replace what?", re.sub('^"|"$', "", self.sought))
        if not word:
            return
        new = self.outside(ui.ask, f"Replace {word} with what? Nothing: it is taken out.", "", False, True)
        if new is None:
            return
        self.close_find()
        self.sought, self.seek = word if word != re.sub('^"|"$', "", self.sought) else self.sought, pattern(word, False)
        count = len(self.places())
        if not count:
            ui.say(f"{word} isn't in this text.", bad=True)
            return
        i = 0 if count == 1 else self.choose(f"Replace {word}", [f"All {count} of them", "One after the other, and ask each time"], status=[(f"{system.many(count, 'place')} with {word}", "plain")])
        if i is None:
            return
        if i == 0:
            whole = "\n".join(note.lines)
            made = re.sub(re.escape(word), lambda m: new, whole, flags=re.I)
            here = note.at
            note.change((0, 0), (len(note.lines) - 1, len(note.lines[-1])), made, "all")
            note.at = min(here[0], len(note.lines) - 1), 0
            self.seek = None
            ui.say(f"Replaced {system.many(count, 'time')}. Ctrl+Z takes it back.")
            return
        done = 0
        note.at, note.mark = (0, 0), None
        for _ in range(count):
            if not self.next():
                break
            self.paint()
            i = self.choose("Replace this one?", ["Yes", "No, go to the next", "Stop"], status=[(shorten(note.lines[note.at[0]].strip(), 100), "plain")])
            if i in (None, 2):
                break
            if i == 0:
                note.change(*note.marked(), new, "one")
                done += 1
        self.seek = None
        ui.say(f"Replaced {system.many(done, 'time')}.")

    # ---------- cut, copy, paste ----------
    def copy(self, cut=False):
        note, ui = self.note, self.ui
        marked = note.marked()
        if not marked:
            ui.say("Mark some text first: drag over it with the mouse, or press Ctrl+A for all of it.")
            return
        ui.text_clip = note.get(*marked)
        if len(ui.text_clip) < 70000 and not os.environ.get("TERM", "").startswith("linux"):
            try:                                            # also to the computer of the person, when the terminal allows it
                os.write(sys.__stdout__.fileno(), b"\x1b]52;c;" + base64.b64encode(ui.text_clip.encode("utf-8", "replace")) + b"\x07")
            except (OSError, ValueError, AttributeError):
                pass
        if cut and self.may_type():
            note.change(*marked, "", "cut")
        ui.say("Cut. Ctrl+V puts it back in." if cut and not self.why else "Copied.")

    def paste(self):
        if not self.may_type():
            return
        if self.ui.text_clip:
            self.write(self.ui.text_clip, "paste")
        else:
            self.ui.say("Nothing is copied in j++ yet. From your own computer: Shift and the right mouse button in PuTTY, Ctrl+Shift+V elsewhere.")

    def may_type(self):
        if self.feed or self.why:
            self.ui.say(("A live log is only for reading." if self.feed else f"{self.why}") + " Save as makes a copy that you can change.")
            return False
        return True

    def write(self, text, kind="type"):
        note = self.note
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        a, b = note.marked() or (note.at, note.at)
        note.change(a, b, text, kind if a == b else "over")

    def erase(self, k):
        note = self.note
        if note.marked():
            note.change(*note.marked(), "", "cut")
            return
        other = note.step(note.at, -1 if k == "backspace" else 1)
        if other != note.at:
            a, b = sorted((note.at, other))
            note.change(a, b, "", "erase" if k == "backspace" else "delete")

    # ---------- files ----------
    def save(self):
        """Ctrl+S. True when the text is saved."""
        ui, note = self.ui, self.note
        if self.why or self.feed:
            return self.save_as()
        if not self.saver:
            return self.save_as()
        if not note.changed and (not self.path or os.path.lexists(self.path)):
            ui.say("Nothing changed since it was saved.")
            return True
        if self.path and self.when and os.path.exists(self.path) and abs(os.stat(self.path).st_mtime - self.when) > 0.01:
            i = self.choose("Somebody else changed this file", ["Save my text anyway", "Stop, so I can look at it first"], status=[(f"{self.path} was changed after you opened it", "warn")])
            if i != 0:
                return False
        ok = self.outside(self.saver, note.text())
        if ok:
            note.saved = note.state
            self.facts()
        elif ui.details:                                    # why the settings can't be used, all of it
            self.outside(ui.show_details)
        return bool(ok)

    def outside(self, fn, *args, **more):
        """Something with questions of its own, with this page behind it."""
        ui = self.ui
        painter, ui.painter = ui.painter, None
        _, _, paper, margin = self.box
        plain = ui.at("ink", "paper")
        ui.backdrop = self.crumbs(), [[(((" " * margin) + clean(self.note.lines[n][a:b])[:paper - margin]).ljust(paper), plain)] for n, p in self.rows if n < len(self.note.lines)
                                      for a, b in [self.pieces(n)[min(p, len(self.pieces(n)) - 1)]]], [(self.title, "plain")], ["", ""], {}
        self.follow(False)
        try:
            return outside(ui, fn, *args, **more)
        finally:
            ui.painter = painter
            self.follow(True)

    def facts(self):
        if self.path:
            try:
                st = os.stat(self.path)
                self.size, self.when = st.st_size, st.st_mtime
            except OSError:
                self.size, self.when = len(self.note.text().encode("utf-8", "surrogateescape")), time.time()

    def save_as(self):
        ui = self.ui
        name = self.title if self.path or self.feed or self.why else ""
        name = re.sub(r"\.(gz|bz2|xz)$", "", re.sub(r"[^\w.@() -]+", "-", name)).strip()
        if self.why or self.feed:
            name = (re.sub(r"\.(txt|log)$", "", name) or "log") + time.strftime("-%Y%m%d-%H%M") + ".txt"
            folder = os.path.expanduser("~/jpp-reports")
        else:
            folder = self.folder
        while True:
            typed = self.ask("Save as which name?", os.path.join(folder, name) if name else "")
            if not typed:
                return False
            path = os.path.normpath(os.path.join(folder, os.path.expanduser(typed)))
            if "." not in os.path.basename(path) and not self.path:
                path += ".txt"
            if os.path.isdir(path):
                ui.say(f"{path} is a folder. Give a name for the file.", bad=True)
                continue
            if os.path.exists(path) and path != self.path:
                i = self.choose(f"{os.path.basename(path)} exists already", ["Replace it (undo brings the old one back)", "Give another name"])
                if i is None:
                    return False
                if i == 1:
                    continue
            break
        text = self.note.text()
        if not self.outside(write_out, ui, path, text):
            return False
        if self.feed:
            return True
        ro = self.why
        self.path, self.title, self.folder, self.why = path, os.path.basename(path), os.path.dirname(path), ""
        self.saver, self.log = lambda new: write_out(ui, path, new), self.log
        self.note.saved = self.note.state
        self.facts()
        if ro:
            ui.say(f"Saved as {path}. This is the copy now, and you can change it.")
        return True

    def may_leave(self):
        """Ask about text that isn't saved. False: stay here."""
        note = self.note
        if self.why or self.feed or not note.changed or not self.saver and not note.text().strip():
            return True
        i = self.choose(f"Save {self.title}?", ["Save it", "Don't save it", "Go on writing"], status=[("Your changes aren't saved yet", "warn")])
        if i == 0:
            return self.save()
        if i != 1:
            self.ui.pending = None                          # a click on Home, but the text comes first
        return i == 1

    def other(self, k):
        """Ctrl+N and Ctrl+O: something else in this window."""
        ui = self.ui
        if not self.may_leave():
            return
        if k == "^n":
            new = Window(ui, Note(), folder=self.folder)
        else:
            from .files import pick
            ui.folder = self.folder
            path = self.outside(pick, ui, "file")
            found = self.outside(prepare, ui, path) if path else None
            if not found:
                return
            new = found
        self.stop()
        self.__dict__.update(new.__dict__)
        ui.msg, ui.details = "", None

    # ---------- a live log ----------
    def start(self):
        if self.feed:
            self.child = subprocess.Popen(self.feed, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
            os.set_blocking(self.child.stdout.fileno(), False)

    def stop(self):
        if self.child:
            try:
                os.killpg(self.child.pid, 15)
            except (ProcessLookupError, PermissionError):
                system.run(["sudo", "-n", "kill", str(self.child.pid)])
            self.child.stdout.close()
            try:
                self.child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            self.child = None

    def hear(self):
        """New lines of a live log."""
        if not self.child or self.held:
            return False
        data = b""
        while len(data) < 400_000:
            try:
                more = os.read(self.child.stdout.fileno(), 65536)
            except BlockingIOError:
                break
            except OSError:
                more = b""
            if not more:
                code = self.child.poll()
                if code is not None:
                    self.ui.say("The log stopped." if not code else f"The log stopped: {self.note.lines[-1][:120]}", bad=bool(code))
                    self.child = None
                break
            data += more
        if not data:
            return False
        *lines, self.rest = (self.rest + data).split(b"\n")
        lines = [ln.decode("utf-8", "replace") for ln in lines]
        lines = [ln for ln in lines if not self.word_only or self.word_only.lower() in ln.lower()]
        note = self.note
        if note.lines == [""]:
            note.lines = []
        note.lines += lines
        self.fresh += 1
        if not note.lines:
            note.lines = [""]
        gone = len(note.lines) - KEPT
        if gone > 0:
            del note.lines[:gone]
            self.top = max(0, self.top[0] - gone), self.top[1]
            note.at, note.mark = (max(0, note.at[0] - gone), 0), None
        if not self.away and not note.marked():
            note.at = len(note.lines) - 1, 0
            self.top = self.last_top()
        return True

    word_only = ""

    # ---------- keys and mouse ----------
    def run(self, tell=""):
        ui = self.ui
        was = ui.painter, ui.backdrop, ui.tick, ui.ctrl_click, ui.raw
        self.trail = list(ui.backdrop[0]) if ui.backdrop else None         # the folder it was opened from
        ui.painter, ui.ctrl_click = self.paint, "right"
        ui.msg, ui.msg_bad, ui.details = tell, False, None
        ui.tick = 250 if self.feed else 1000
        ui.raw_keys(True)
        self.follow(True)
        self.start()
        try:
            ui.scr.timeout(ui.tick)
            self.measure()
            self.show_pointer() if not self.feed else None
            while True:
                self.hear()
                self.paint()
                k = ui.getkey()
                if k in (None, "", "resize"):
                    if k == "resize":
                        self.layouts.clear()
                    continue
                k, y, what = ui._mouse_key(k)
                if k in (None, ""):
                    continue
                if self.press(k, y, what):
                    return self
                if ui.pending and not isinstance(ui.pending, Place):
                    ui.pending = None
                if isinstance(ui.pending, Here):
                    ui.pending = None
        except (SystemExit, Exception):
            self.rescue()
            raise
        finally:
            self.stop()
            self.follow(False)
            ui.painter, ui.backdrop, ui.tick, ui.ctrl_click, raw = was
            ui.scr.timeout(ui.tick)
            ui.raw_keys(raw)

    def rescue(self):
        """The connection broke, or j++ did: keep what wasn't saved."""
        if self.note.changed and not self.why and not self.feed:
            try:
                folder = os.path.expanduser("~/jpp-not-saved")
                os.makedirs(folder, mode=0o700, exist_ok=True)
                with open(os.open(os.path.join(folder, os.path.basename(self.title) or "text"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                    f.write(self.note.text().encode("utf-8", "surrogateescape"))
            except OSError:
                pass

    def press(self, k, y=0, what=None):
        """One key. True: close the window."""
        ui, note = self.ui, self.note
        reading = bool(self.why or self.feed)
        if k == "mouse":
            return self.mouse(what)
        ui.msg, ui.msg_bad, ui.details = "", False, None
        if k in ("find-up", "find-down"):
            self.next(1 if k == "find-down" else -1)
            return False
        if k == "find-box":
            self.inbox, self.col = True, max(0, min(len(self.sought), ui.pointer[1] - self.field[0] + self.field[1]))
            return False
        if k == "find-close" or k == "esc" and self.looking:
            self.close_find()
            return False
        if self.looking and (self.inbox or reading and k not in ("home", "end")) and self.in_find(k):
            self.inbox = True
            return False
        big = k.startswith("s-")
        move = k[2:] if big else k
        if k in ("esc", "place", "^q"):
            return self.may_leave()
        if move in ("up", "down", "left", "right", "home", "end", "pgup", "pgdn", "^home", "^end", "^left", "^right"):
            self.go(move, big, reading)
        elif k == "^s":
            self.save()
        elif k == "saveas":
            self.save_as()
        elif k in ("^n", "^o"):
            self.other(k)
        elif k == "^z" and not reading:
            ui.say("Nothing more to undo.") if not note.undo() else self.show_pointer()
        elif k == "^y" and not reading:
            ui.say("Nothing to do again.") if not note.redo() else self.show_pointer()
        elif k in ("^c", "^x"):
            self.copy(cut=k == "^x")
        elif k == "^v":
            self.paste()
            self.show_pointer()
        elif k == "^a":
            note.mark, note.at = (0, 0), (len(note.lines) - 1, len(note.lines[-1]))
        elif k == "^f" or k == "/" and reading:
            self.find()
        elif k in ("^g", "f3"):
            self.next() if self.seek else self.find()
        elif k in ("^h", "^r") and self.may_type():
            self.replace()
            self.show_pointer()
        elif k == "^w":
            self.wrap = not self.wrap
            self.layouts.clear()
            self.top = self.top[0], 0
            self.show_pointer()
        elif k == "refresh":                                # a log has more lines by now
            found = self.outside(load, ui, self.path)
            if found:
                self.fresh += 1
                last = note.at[0] >= len(note.lines) - 1
                note.lines, note.mark, self.size, self.when, self.layouts = found.text.split(note.eol), None, found.size, found.when, {}
                note.at = (len(note.lines) - 1, 0) if last else (min(note.at[0], len(note.lines) - 1), 0)
                self.show_pointer()
        elif k == "hold" or k == " " and self.feed:
            self.held = not self.held
        elif k == "f1" or k == "?" and reading:
            self.outside(ui.page, "Help for the text window", HELP)
        elif k in ("backspace", "delete"):
            if self.may_type():
                self.erase(k)
                self.show_pointer()
        elif k in ("enter", "tab") or len(k) == 1 and (k.isprintable() or ord(k) > 127):
            if self.may_type():
                self.write(self.burst({"enter": "\n", "tab": "\t"}.get(k, k)))
                self.show_pointer()
        elif k == "pasted":
            if self.may_type():
                self.write(ui.pasted, "paste")
                self.show_pointer()
        return False

    def burst(self, text):
        """Letters that came together, like something pasted by the terminal, go in at once."""
        ui = self.ui
        ui.scr.timeout(0)
        try:
            while len(text) < 100_000:
                k = ui._key()
                if k is None:
                    break
                if k in ("enter", "tab") or len(k) == 1:
                    text += {"enter": "\n", "tab": "\t"}.get(k, k)
                else:
                    ui.later = k
                    break
        finally:
            ui.scr.timeout(ui.tick)
        return text

    def go(self, k, big, reading):
        """Arrows and pages. In a text for reading they move the page."""
        note = self.note
        if reading and k in ("up", "down", "pgup", "pgdn", "home", "end", "^home", "^end") and not big:
            if k in ("home", "^home"):
                self.top, self.away = (0, 0), True
            elif k in ("end", "^end"):
                self.top, self.away = self.last_top(), False
            else:
                self.scroll({"up": -1, "down": 1, "pgup": 1 - self.view, "pgdn": self.view - 1}[k])
            note.at, note.mark = (self.top[0], 0) if not note.marked() else note.at, note.mark
            return
        if big and note.mark is None:
            note.mark = note.at
        elif not big and note.marked() and k in ("left", "right"):
            note.at, note.mark = note.marked()[0 if k == "left" else 1], None
            self.show_pointer()
            return
        elif not big:
            note.mark = None
        n, p, x = self.where(note.at)
        x = x if self.wish is None or k not in ("up", "down", "pgup", "pgdn") else self.wish
        if k in ("left", "right"):
            note.at = note.step(note.at, 1 if k == "right" else -1)
        elif k in ("^left", "^right"):
            note.at = note.jump(note.at, 1 if k == "^right" else -1)
        elif k in ("up", "down", "pgup", "pgdn"):
            by = {"up": -1, "down": 1, "pgup": 1 - self.view, "pgdn": self.view - 1}[k]
            row = self.shift((n, p), by)
            if row == (n, p):
                note.at = (0, 0) if by < 0 else (len(note.lines) - 1, len(note.lines[-1]))
            else:
                note.at = self.place(*row, x)
                if k in ("pgup", "pgdn"):
                    self.top = min(self.shift(self.top, by), self.last_top())
        elif k in ("home", "end"):
            a, b = self.pieces(n)[p]
            note.at = (n, a if k == "home" else b if p == len(self.pieces(n)) - 1 else b - 1)
        else:
            note.at = (0, 0) if k == "^home" else (len(note.lines) - 1, len(note.lines[-1]))
        self.wish = x if k in ("up", "down", "pgup", "pgdn") else None
        self.show_pointer()

    def spot(self):
        """The place in the text under the mouse."""
        y, x = self.ui.pointer
        first, x0, _, _ = self.box
        row = y - first
        if row < 0:
            row = 0
        if row >= len(self.rows):
            return len(self.note.lines) - 1, len(self.note.lines[-1])
        return self.place(*self.rows[row], x - x0 + self.left)

    def mouse(self, what):
        ui, note = self.ui, self.note
        y, x = ui.pointer
        first = self.box[0]
        inside = first - 1 <= y < first + self.view + 1
        if what in ("up", "down"):
            self.scroll(3 if what == "down" else -3)
        elif what == "drag":
            if self.drag:
                if y < first:
                    self.scroll(-2)
                elif y >= first + self.view:
                    self.scroll(2)
                note.at = self.spot() if y < first + self.view or self.top == self.last_top() else self.place(*self.shift(self.top, self.view - 1), x - self.box[1])
        elif what == "release":
            if self.drag:
                self.drag = False
                if note.mark == note.at:
                    note.mark = None
        elif not inside:
            return False
        elif what == "click":
            ui.msg, ui.msg_bad = "", False
            note.at = self.spot()
            note.mark, self.drag, self.wish = note.at, True, None
            self.inbox = self.inbox and bool(self.why or self.feed)
            self.away = True if self.feed and y < first + self.view - 1 else self.away
        elif what == "shift":
            note.mark = note.at if note.mark is None else note.mark
            note.at = self.spot()
        elif what == "double":
            self.drag = False
            note.mark, note.at = note.word_at(self.spot())
        elif what == "right":
            self.menu()
        return False

    def menu(self):
        """The right mouse button, like in Notepad."""
        ui, note = self.ui, self.note
        marked = note.marked()
        here = self.spot()
        if not (marked and marked[0] <= here <= marked[1]):
            note.at, note.mark, marked = here, None, None
            self.paint()
        rows = [("Undo", "^z") if note.done else None, ("Cut", "^x") if marked else None, ("Copy", "^c") if marked else None, ("Paste", "^v"), ("Delete", "delete") if marked else None, ("Select all", "^a"),
                ("Find", "^f"), ("Replace", "^h"), ("Save", "^s") if note.changed else None, ("Save as", "saveas")]
        if self.why or self.feed:
            rows = [("Copy", "^c") if marked else None, ("Copy this line", "line") if not marked else None, ("Select all", "^a"), ("Find", "^f"), ("Refresh", "refresh") if self.path and not self.feed else None, ("Save as", "saveas")]
        rows = [r for r in rows if r]
        i = ui.popup(*ui.pointer, "Text", [(r[0], "") for r in rows])
        if i is None:
            return
        if rows[i][1] == "line":
            note.mark, note.at = (here[0], 0), (here[0], len(note.lines[here[0]]))
            self.copy()
        else:
            self.press(rows[i][1])


def outside(ui, fn, *args, **more):
    """Run something with lists or questions of its own, with Ctrl+C meaning "stop" again and the mouse as usual."""
    raw = ui.raw
    ui.raw_keys(False)
    was, ui.tick = ui.tick, 1000
    ui.scr.timeout(1000)
    try:
        return fn(*args, **more)
    finally:
        ui.tick = was
        ui.scr.timeout(was)
        ui.raw_keys(raw)


# ---------- how it is opened ----------

def write_out(ui, path, text):
    """Save a text. Own files at once, others after a look at what changes. Undo brings the old text back."""
    from .files import careful, inside, needs_admin
    from .steps import Put, carry_out
    folder = os.path.dirname(path)
    if inside(folder, os.path.expanduser("~")) and not os.path.isdir(folder):
        os.makedirs(folder, mode=0o700, exist_ok=True)
    return bool(carry_out(ui, f"Save {os.path.basename(path)}?", [Put(path, text, root=needs_admin(path))], f"Saved {path}.", ask=careful(path), quiet=True))


def prepare(ui, path, find="", line=None, end=True):
    """The window for a file, or None after saying what is wrong."""
    found = load(ui, path, end)
    if not found:
        return None
    why = found.why or ("This is for reading." if for_reading(path) else "")
    return Window(ui, Note(found.text), path, why=why, save=lambda new: write_out(ui, path, new), size=found.size, when=found.when, find=find, line=line)


def open_file(ui, path, find="", line=None, tell=""):
    """Read or change a text file. tell: what to say about it at first."""
    if ui.leaving():
        return
    window = prepare(ui, path, find, line)
    if window:
        ui.opened(f"Opened {path}", ("" if os.access(path, os.R_OK) else "sudo ") + f"less {quote(path)}")
        ui.read(window, tell)


def new_file(ui, path):
    """A text that isn't there yet. It is made with the first save, or here when it can be."""
    ui.read(Window(ui, Note(), path, save=lambda new: write_out(ui, path, new)))


def edit_text(ui, title, text, save, path=None, line=None):
    """Change a text that a job saves in its own way, like the settings of a service. save(new) gives True when it is saved."""
    ui.read(Window(ui, Note(text), path, title=title, save=save, line=line, log=False, size=len(text.encode("utf-8", "surrogateescape")) if path else None))


def show_text(ui, title, text, find="", log=None):
    """Something to read that isn't a file."""
    ui.read(Window(ui, Note(text), title=title, why="This is for reading.", find=find, log=log))


def live(ui, title, cmd, root=False, only=""):
    """Follow a log: new lines come in at the end. cmd: a list. only: just the lines with this word."""
    if ui.leaving():
        return
    ok, why = ui.allowed(cmd)
    if not ok:
        ui.say(why, bad=True)
        return
    if root and os.geteuid() != 0 and ui.can_admin():
        if not ui.ensure_root("to look at something only admins may see", cmd):
            return
        cmd = ["sudo", "-n"] + list(cmd)
    window = Window(ui, Note(), title=title, feed=list(cmd), log=True)
    window.word_only = only
    ui.read(window)

