"""Folders the way Windows shows them: small boxes that can be clicked, each with its real name, its size and its date.

Everything where people look for something and open it uses this: folders, what a search found, the logs, the Trash, what is
in a packed file. Each of them is a Source: it says what there is, and what opening, going back and deleting mean there.
A list with one line for each thing, the classic view, is there too: right mouse button, Classic view.
"""
import bisect
import os
import re
import shlex
import subprocess
import threading
import time

from . import system
from .theme import S, asc
from .things import Again
from .ui import WORDS, Here, shorten

class Tile:
    """One box. name: as it is on the disk. kind: folder, text, packed, program, back, use, job, live or other, or a function that finds
    it out when the box is drawn. size: bytes, or a function that gives them later. note: words instead of the size. more: one more
    line, like the folder something is from. group: the heading above it."""

    def __init__(self, name, kind="other", size=None, when=None, path=None, note="", more="", thing=None, data=None, group="", num=""):
        self.name, self._kind, self.size, self.when, self.path, self.note = name, kind, size, when, path, note
        self.more, self.thing, self.data, self.group, self.num = more, thing, data, group, num
        self.words = False                                  # the name is a sentence of j++, like "Recent errors", and may take both lines

    @property
    def kind(self):
        if callable(self._kind):
            self._kind = self._kind()
        return self._kind

    @property
    def id(self):
        """What makes it this box and no other one: two files in two folders can have the same name."""
        return self.path, self.name, self.more

    @property
    def real(self):
        return self._kind not in ("back", "use")

    def bytes(self):
        return self.size() if callable(self.size) else self.size

    def second(self, room=99):
        """The line under the name: the size and the date, as much as fits."""
        if self.note:
            return self.note
        size = self.bytes()
        first = system.gigabytes(size) if size is not None else asc("\u2026") if callable(self.size) else ""
        whens = []
        if self.when:
            t = time.localtime(self.when)
            day = time.strftime("%d %b" if t.tm_year == time.localtime().tm_year else "%d %b %Y", t)
            whens = [(day + time.strftime(" %H:%M", t), ("   ", "  ")), (day, ("   ", "  ", " "))]
        ways = [first + gap + when for when, gaps in whens for gap in (gaps if first else ("",))] + [first]
        return next((text for text in ways if len(text) <= room), ways[-1])


class Source:
    """What a window with boxes shows. can: what goes there: copy, new, paste, rename, trash, several, sort. tool: more buttons above the
    boxes, as (text, what it does with the window's ui and the chosen boxes)."""

    can, note, tool, wide, picks = frozenset(), "This folder is empty.", (), 0, None

    def crumbs(self, ui):
        return ui._crumbs(self.title)

    title, where = "", ""

    def tiles(self, ui):
        return []

    def line(self):
        """The Linux command that goes there or shows the same, or ""."""
        return ""

    def up(self):
        """Where the box Up goes, or None when there is nothing above."""
        return None

    def open(self, ui, tile):
        """Gives a Source to go into, or None when it did something by itself."""

    def thing(self, tile, many=()):
        return tile.thing

    def here(self, ui, many):
        """What a click of the right button next to the boxes is about."""
        return None

    def delete(self, ui, tiles):
        """The button Delete, or the key."""

    def at(self, path):
        """The same kind of view for another folder, when somebody types a path."""
        from .places import Folder
        return Folder(path, self.picks)

    def says(self, tiles):
        """The line above the boxes."""
        return system.many(len(tiles), "thing")

    def key(self):
        """Two views of the same place have the same key, so that Esc knows where it was."""
        return type(self).__name__, self.title, self.where


# ---------- how big is a folder? ----------

class Sizes:
    """Measures folders in the background, one after the other, and with the lowest priority. What only an admin may see is
    left out. A folder is measured again after two minutes."""

    def __init__(self):
        self.known, self.asked, self._wake, self._alive = {}, [], threading.Event(), False

    def of(self, path):
        size, at = self.known.get(path, (None, 0))
        if time.monotonic() - at > 120 and path not in self.asked:
            self.asked.append(path)
            if not self._alive:
                self._alive = True
                threading.Thread(target=self._work, daemon=True).start()
            self._wake.set()
        return size

    def forget(self, path=None):
        for p in list(self.known):
            if path is None or path == p or path.startswith(p.rstrip("/") + "/") or p.startswith(path.rstrip("/") + "/"):
                self.known.pop(p, None)

    def only(self, folder):
        """Somebody went to another folder: what is no longer on the screen can wait."""
        self.asked[:] = [p for p in self.asked if os.path.dirname(p) == folder]

    def _work(self):
        while True:
            while self.asked:
                path = self.asked[-1] if len(self.asked) > 200 else self.asked[0]
                try:
                    out = subprocess.run([*(["ionice", "-c", "3"] if system.have("ionice") else []), "nice", "-n", "19", "du", "-sxB1", "--", path], capture_output=True, text=True, errors="replace", timeout=90, stdin=subprocess.DEVNULL,
                                         start_new_session=True).stdout
                    size = int(out.split()[0]) if out[:1].isdigit() else None
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    size = None
                self.known[path] = size, time.monotonic()
                if path in self.asked:
                    self.asked.remove(path)
            self._wake.wait()
            self._wake.clear()


sizes = Sizes()


# ---------- the boxes as rows ----------

def icon(kind):
    """Two rows of three or four letters, the colour and the ground."""
    plain = S["full"] == "#"
    return {"folder": (("__  ", "|__|") if plain else ("\u2588\u2588\u2584\u2584", "\u2588\u2588\u2588\u2588"), "orange", "panel"),
            "text": ((S["text"] * 3,) * 2, "ink", "paper"),
            "packed": (("[:]",) * 2 if plain else ("\u2591\u2588\u2591",) * 2, "yellow", "panel"),
            "program": ((">_ ", "   "), "white", "chip"),
            "back": ((S["back"] + S["h"] * 2, "   "), "orange", "panel"),
            "use": ((S["on"][:1] + "  ", "   "), "green", "panel"),
            "job": ((S["play"] + "  ", "   "), "orange", "panel"),
            "find": ((S["find"].ljust(3)[:3], "   "), "orange", "panel"),
            "live": ((S["on"][:1] + "  ", "   "), "red", "panel"),
            }.get(kind, ((S["empty"] * 3,) * 2, "soft", "chip"))


def fit_name(name, room):
    """A name that is too long keeps its start and its end: access.log.12.gz says more than access.lo."""
    if len(name) <= room:
        return name
    dots = S["dots"]
    end = min(max(4, room // 3), 9)
    return name[:max(1, room - end - len(dots))] + dots + name[-end:]


class Shape:
    """What boxes and lines have in common."""

    def last_top(self, view):
        """Where the last page starts."""
        return max(0, len(self) - view)

    def turn(self, scroll, view, down):
        """The mouse wheel: the page moves, and the chosen one stays on the screen. Gives (the chosen one, where the page starts)."""
        to = max(0, min(self.last_top(view), scroll + (self.step if down else -self.step)))
        if to == scroll:                                    # everything is there already, or this is the end
            next_ = self.move("down" if down else "up", view)
            return self.sel if next_ is None else next_, scroll
        while True:
            first, last = self.rows_of(self.sel)
            way = "down" if first < to else "up" if last >= to + view else None
            next_ = self.move(way, view) if way else None
            if next_ in (None, self.sel):
                return self.sel, to
            self.sel = next_


class Boxes(Shape):
    """The rows of all boxes. They are only made when they are on the screen, so a folder with 20,000 files opens at once."""

    def __init__(self, ui, tiles, sel, many, w, wide=0, cut=()):
        self.ui, self.tiles, self.sel, self.many, self.cut = ui, tiles, sel, many, cut
        self.extra = any(t.more for t in tiles)
        self.high = self.step = 5 if self.extra else 4
        names = sorted(len(t.name) for t in tiles)
        need = max(24, wide, min(names[int(len(names) * 0.8)] + 9, 44)) if names else 24
        self.cols = max(1, min(8, (w + 1) // (need + 1), len(tiles) if w // (need + 1) >= len(tiles) > 2 else 8))
        full = min(w, self.cols * 46 + self.cols - 1)
        each = (full - (self.cols - 1)) // self.cols
        self.widths = [each + (n < (full - (self.cols - 1)) % self.cols) for n in range(self.cols)]
        self.bands, self.starts, row, n = [], [], 0, 0          # (number of the first box, how many) or a heading
        while n < len(tiles):
            group = tiles[n].group
            if group and (not n or tiles[n - 1].group != group):
                self.bands.append(group)
                self.starts.append(row)
                row += 1
            m = n
            while m < len(tiles) and m - n < self.cols and tiles[m].group == group:
                m += 1
            self.bands.append((n, m - n))
            self.starts.append(row)
            row += self.high
            n = m
        self.rows, self.made = row, {}

    def __len__(self):
        return self.rows

    def __getitem__(self, n):
        b = bisect.bisect_right(self.starts, n) - 1
        band = self.bands[b]
        if isinstance(band, str):
            return [(asc(band), self.ui.at("soft", bold=True))]
        if b not in self.made:
            first, count = band
            boxes = [self.box(i, self.widths[i - first]) for i in range(first, first + count)]
            self.made[b] = [[part for j, box in enumerate(boxes) for part in ([(" ", 0)] if j else []) + box[r]] for r in range(self.high)]
        return self.made[b][n - self.starts[b]]

    def box(self, i, w):
        ui, t, on = self.ui, self.tiles[i], i == self.sel
        chosen = t.id in self.many and t.real
        fill = "lift" if chosen else "panel"
        (one, two), tone, ground = icon(t.kind)
        if ground == "panel":
            ground = fill
        room = w - 4 - 5
        fade = t.path in self.cut
        name, under = fit_name(clean(t.name), room), clean(t.second(room))
        under = under if len(under) <= room else fit_name(under, room) if "/" in under else shorten(under, room)
        if t.words and len(clean(t.name)) > room:
            name = shorten(clean(t.name), room) if " " not in clean(t.name)[:room + 1] else clean(t.name)[:room + 1].rsplit(" ", 1)[0]
            rest = clean(t.name)[len(name):].strip()
            under, second = (shorten(rest, room), "white") if name + " " + rest == clean(t.name) else (under, "soft")
        else:
            second = "soft"
        big = t.kind != "folder" and (t.bytes() or 0) >= 1e9 if not callable(t.size) or t.kind != "folder" else (t.bytes() or 0) >= 1e10
        lines = [[(one, ui.at(tone, ground, ground != "paper")), (" " * (5 - len(one)), ui.at("text", fill)), (name, ui.at("orange" if on else "faint" if fade else "white", fill, not fade))],
                 [(two, ui.at(tone, ground, ground != "paper")), (" " * (5 - len(two)), ui.at("text", fill)), (under, ui.at("orange" if big or on and second == "white" else second, fill, second == "white"))]]
        if self.extra:
            third = clean(t.more)
            lines.append([(" " * 5, ui.at("text", fill)), (fit_name(third, room) if "/" in third else third if len(third) <= room else third[:room - len(S["dots"])] + S["dots"], ui.at("faint", fill))])
        mark = [(f" {S['ok'] if len(S['ok']) == 1 else '*'} ", ui.at("orange", bold=True))] if chosen else ()
        number = [(f" {t.num} ", ui.at("orange" if on else "faint", bold=on))] if t.num else []
        return ui.box(w, number, lines, ui.at("orange" if on else "line", bold=on), mark, fill)

    def cut_name(self):
        """The whole name of the box that is chosen, when it isn't there completely."""
        t = self.tiles[self.sel] if self.tiles else None
        return "" if not t or len(clean(t.name)) <= self.widths[self.at(self.sel)[1]] - 9 else clean(t.name)

    def at(self, i):
        """(band, column) of a box."""
        b = next(b for b, x in enumerate(self.bands) if not isinstance(x, str) and x[0] <= i < x[0] + x[1])
        return b, i - self.bands[b][0]

    def focus(self):
        if not self.tiles:
            return None
        b = self.at(self.sel)[0]
        top = self.starts[b] - (1 if b and isinstance(self.bands[b - 1], str) else 0)
        return top, self.starts[b] + self.high - 1

    def rows_of(self, i):
        first = self.starts[self.at(i)[0]]
        return first, first + self.high - 1

    def last_top(self, view):
        """The last page starts with a whole box, also when there is a gap at its end."""
        rest = max(0, self.rows - view)
        b = bisect.bisect_right(self.starts, rest) - 1
        return rest if rest == self.starts[b] or b + 1 == len(self.starts) else self.starts[b + 1]

    def block(self, row, top):
        """The first and the last row of the boxes at this row. At the bottom of the screen a heading belongs to the boxes under it."""
        b = bisect.bisect_right(self.starts, row) - 1
        high = self.high if not isinstance(self.bands[b], str) else 1 if top else self.high + 1
        return self.starts[b], self.starts[b] + high - 1

    def hit(self, row, col):
        """The number of the box at this place, or None."""
        if not 0 <= row < self.rows:
            return None
        band = self.bands[bisect.bisect_right(self.starts, row) - 1]
        if isinstance(band, str):
            return None
        x = 0
        for n in range(band[1]):
            if x <= col < x + self.widths[n]:
                return band[0] + n
            x += self.widths[n] + 1
        return None

    def move(self, k, view):
        """Where an arrow goes. None: up from the first row, to the line at the top."""
        sel, last = self.sel, len(self.tiles) - 1
        if k in ("left", "right"):
            return max(0, min(last, sel + (1 if k == "right" else -1)))
        if k in ("home", "end"):
            return 0 if k == "home" else last
        b, col = self.at(sel)
        steps = 1 if k in ("up", "down") else max(1, view // self.high)
        found = [n for n, x in enumerate(self.bands) if not isinstance(x, str)]
        at = found.index(b) + (steps if k in ("down", "pgdn") else -steps)
        if at < 0 and k == "up":
            return None
        first, count = self.bands[found[max(0, min(len(found) - 1, at))]]
        return min(first + col, first + count - 1) if k != "down" or at < len(found) else sel


def screen(ui, scr, w):
    """A screen of j++ with small boxes in place of cards, like Logs. Gives its rows, {item number: where it is} and nothing else."""
    tiles = [Tile(it.title, it.look, note=it.body, group=it.group, num=it.key) for it in scr.items[1:]]
    for t in tiles:
        t.words = not t.name.startswith(("/", "~"))
    scr.box = box = Boxes(ui, tiles, scr.sel - 1, (), w)
    scr.cols, places = box.cols, {}
    for i in range(len(tiles)):
        band, col = box.at(i)
        x = sum(box.widths[:col]) + col
        places[i + 1] = box.starts[band], box.starts[band] + box.high - 1, x, x + box.widths[col]
    return list(box), places, []


class Lines(Shape):
    """The classic view: one line for each thing."""

    cols, step = 1, 3

    def __init__(self, ui, tiles, sel, many, w, wide=0, cut=()):
        self.tiles, self.sel = tiles, sel
        room = min(max([len(t.name) + 2 for t in tiles] + [20]), max(20, w - 41))
        texts = []
        for t in tiles:
            size = t.bytes() if t.kind != "folder" else None
            texts.append("..  (one folder up)" if t.kind == "back" else f"{(clean(t.name) + ('/' if t.kind == 'folder' and t.path else ''))[:room - 1]:<{room}}"
                         + ("  ".join(x for x in (t.second(), t.more) if x) if t.note or t.more else f"{'' if size is None else system.gigabytes(size):>9}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(t.when)) if t.when else ''}"))
        self.drawn = ui.pick_rows(range(len(tiles)), texts, sel, lambda i: "yellow" if tiles[i].id in many and tiles[i].real else "white" if tiles[i].kind == "folder" else None)

    def __len__(self):
        return len(self.drawn)

    def __getitem__(self, n):
        return self.drawn[n]

    def cut_name(self):
        return ""

    def focus(self):
        return (self.sel, self.sel) if self.tiles else None

    def rows_of(self, i):
        return i, i

    def hit(self, row, col):
        return row if 0 <= row < len(self.tiles) else None

    def move(self, k, view):
        if k == "up" and not self.sel:
            return None
        step = {"up": -1, "down": 1, "pgup": -view, "pgdn": view, "home": -10 ** 9, "end": 10 ** 9}.get(k, 0)
        return max(0, min(len(self.tiles) - 1, self.sel + step))


def clean(text):
    from .ui import clean as safe
    return safe(text)


# ---------- the window ----------

HELP = """This screen shows a folder, or things that can be opened, as small boxes.

One click chooses a box, a double click or Enter opens it. The box Up is the folder above. Back and Esc go to where you were before.
The arrows move from box to box, the mouse wheel and PgUp and PgDn go through many of them.
Several at once: hold Ctrl and click, or press the button Select several and click. Space does the same with the keys, and
Ctrl+A chooses everything here. Delete then takes all of them.
The right button shows what you can do with a box. Next to the boxes it shows what you can do here, like a new text file,
the biggest first, or the classic view with one line for each file.

Ctrl+C: copy. Ctrl+X: cut, to move it. Ctrl+V: paste into the folder that is open.
Ctrl+R: give it another name. Del: move it to the Trash. Ctrl+N: make a new file or folder.

In the input box you can type:
    part of a name          shows only what fits
    /var/www or ../shop     goes to that folder
    new folder reports      and other plain English, like: zip shop, or who can open shop
    ls -l                   any Linux command, it runs in this folder
    ./hello.sh              starts that program, and what it says stays until you press Enter
    L                       the Linux shell, in this folder

Everything here can be taken back: type undo."""


def outside(ui, fn, *args):
    """Run something that isn't a window with boxes, with Ctrl+C meaning "stop" again."""
    raw = ui.raw
    ui.raw_keys(False)
    try:
        return fn(*args)
    finally:
        ui.raw_keys(raw)


def show(ui, src, hint=""):
    """Show a Source, and what is opened from it. Gives back what was chosen when the source is there to choose from."""
    if hint:
        ui.msg, ui.msg_bad = hint, False
    behind, ctrl, raw = ui.backdrop, ui.ctrl_click, ui.raw
    ui.ctrl_click = "ctrl"          # chooses several, like in Windows
    ui.raw_keys(True)               # so Ctrl+C, Ctrl+X, Ctrl+V and Ctrl+Z reach j++ as keys
    try:
        return ui.browse(Window(ui, src))
    finally:
        ui.backdrop, ui.ctrl_click = behind, ctrl
        ui.raw_keys(raw)


class Window:
    def __init__(self, ui, src):
        self.ui, self.src, self.trail = ui, src, []
        self.sel, self.scroll, self.buf, self.many, self.stale, self.land = 0, 0, "", set(), True, None
        self.several, self.anchor, self.wish, self.all = False, None, [], []
        self.aimed = self.result = None
        self.first, self.told = True, ""

    @property
    def classic(self):
        return self.ui.settings.get("folders") == "classic"

    # ---------- going somewhere ----------
    def go(self, src, back=False):
        """Into another folder. back: one step back, to the box that was open."""
        if not back:
            self.trail.append((self.src, self.tiles[self.sel].id if self.tiles else None, self.scroll))
            self.trail = self.trail[-60:]
        came, self.src = self.src, src
        self.buf, self.sel, self.scroll, self.many, self.several, self.stale, self.first = "", 0, 0, set(), False, True, True
        self.anchor, self.aimed = None, None
        self.land = getattr(came, "name", None) if not back else None
        self.ui.msg, self.ui.details = "", None

    def back(self):
        """Esc. False when this was the first window."""
        if not self.trail:
            return False
        src, name, scroll = self.trail.pop()
        self.go(src, back=True)
        self.land, self.scroll = name, scroll
        return True

    def do(self, fn, *args):
        """Run a job of j++ here, and look again."""
        ui = self.ui
        if getattr(self.src, "path", None):
            try:
                os.chdir(self.src.path)
            except OSError:
                pass
        before, deep = ui.stack, len(ui.stack)
        outside(ui, ui.safely, lambda: fn(*args))
        if not ui.pending and (ui.stack is not before or len(before) > deep):
            ui.pending = Here()             # it opened a screen of its own, so this window closes
        self.stale = True
        if getattr(self.src, "path", None):
            sizes.forget(self.src.path)

    # ---------- what is there ----------
    def look(self):
        """Read the folder again. False when that can't be done and there is nowhere to go back to."""
        ui = self.ui
        while self.stale:
            was = {t.id for t in self.all}
            try:
                found = self.src.tiles(ui)
            except OSError as e:
                text = f"Couldn't open {self.src.where or self.src.title}: {e.strerror}"
                if not self.back():
                    ui.say(text, bad=True)
                    return False
                ui.say(text, bad=True)
                continue
            self.stale = False
            order = ui.settings.get("folder order", "name")
            if order != "name" and "sort" in self.src.can:
                def rank(t):
                    return -((t.bytes() or 0) if order == "size" else (t.when or 0))
                found = [t for t in found if not t.real] + sorted((t for t in found if t.real), key=rank)
            self.all = found
            ids = {t.id for t in found}
            self.many &= ids
            new = list(ids - was) if not self.first else []
            if self.land is None and len(new) == 1 and was:
                self.land = new[0]                       # stand on what was just made
            if self.first and self.land is None:
                self.sel = next((n for n, t in enumerate(found) if t.kind not in ("back",)), 0)
            self.first = False
            ui.folder = getattr(self.src, "path", None) or getattr(ui, "folder", None)
            line = "" if self.src.picks else self.src.line()
            if line and line != self.told:
                ui.opened(f"Opened {self.src.where or self.src.title}", line)
            self.told = line
        return True

    @property
    def tiles(self):
        words = self.buf.lower().strip()
        if words == getattr(self, "_words", None) and self._from is self.all:
            return self._shown
        self._words, self._from = words, self.all
        self._shown = [t for t in self.all if words in t.name.lower() or words in t.note.lower()] if words and not words.isdigit() else self.all
        return self._shown

    # ---------- one round ----------
    def run(self):
        ui = self.ui
        while True:
            if not self.look():
                return None
            tiles = self.tiles
            if self.land is not None:
                self.sel = next((n for n, t in enumerate(tiles) if self.land in (t.id, t.name)), self.sel)
                self.land = None
            self.sel = max(0, min(self.sel, len(tiles) - 1))
            top, view = self.draw(tiles)
            here = tiles[self.sel] if tiles else None
            if self.wants:
                k = self.menu(here)
            else:
                k, y, what = ui._mouse_key(ui.getkey())
            if k not in (None, "", "resize"):
                if k == "mouse":
                    done = self.mouse(tiles, y - top + self.scroll, ui.pointer[1] - ui.left, what, view, top <= y < top + view)
                else:
                    done = self.press(k, tiles, here, view)
                if done:
                    return self.result
            while ui.pending:                                # typed on a file or a list that was open
                text = str(ui.pending).strip()
                if isinstance(ui.pending, Here) or self.src.picks or text.lower() in ("menu", "home", "exit", "quit"):
                    return None
                ui.pending = None
                self.do(ui.handle_text, text)

    wants = ""

    def draw(self, tiles):
        ui, src = self.ui, self.src
        crumbs, chosen = src.crumbs(ui), [t for t in self.all if t.id in self.many]
        said = src.says([t for t in self.all if t.real])
        status = [(said, "plain")]
        if chosen:
            total = sum(t.bytes() or 0 for t in chosen)
            status = [(f"{len(chosen)} chosen" + (f" {S['dot']} {system.gigabytes(total)}" if total else ""), "plain")]
        if ui.clip and "paste" in src.can:
            mode, paths = ui.clip
            status.append((f"{'Copied' if mode == 'copy' else 'Cut'}: {paths[0] if len(paths) == 1 else str(len(paths)) + ' things'}", "plain"))
        tools = [] if src.picks == "folder" else self.tools(tiles, chosen)
        box, shape = [None], Lines if self.classic else Boxes

        def body(w, view):
            box[0] = shape(ui, tiles, self.sel, self.many, w, src.wide, ui.clip[1] if ui.clip and ui.clip[0] != "copy" else ())
            return (box[0], box[0].focus()) if tiles else ([[], [(f"  {'Nothing here has that in its name. Enter runs what you typed.' if self.buf else src.note}", ui.at("faint"))]], None)
        lead = shape(ui, tiles, self.sel, self.many, ui.scr.getmaxyx()[1] - 2, src.wide).cut_name() if tiles and shape is Boxes else ""
        does = {"copy": [("^C", "copy"), ("^X", "cut")], "paste": [("^V", "paste")], "rename": [("^R", "rename")], "trash": [("Del", "delete")], "new": [("^N", "new")]}
        keys = [("Enter", "open"), *(key for what, group in does.items() if what in src.can for key in group), ("?", "help"), ("Esc", "back")]
        self.scroll, top, view = ui.frame(crumbs, body, lead, status, buf=self.buf, scroll=self.scroll, keys=keys, tools=tools, right=[src.where, ""])
        self.box = box[0]
        ui.backdrop = crumbs, box[0] if tiles else [], status, [src.where, ""], {"lead": lead, "scroll": self.scroll, "keys": keys, "tools": tools}
        return top, view

    def tools(self, tiles, chosen):
        """The buttons above the boxes."""
        src = self.src
        found = [(f"{S['back']} Back", "esc", True)]                 # to where somebody came from, like everywhere. One folder up is a box
        found += [(text, f"tool{n}", False) for n, (text, _) in enumerate(src.tool)] if self.all else []
        if self.all and "several" in src.can:
            found.append((f"Select several{': on' if self.several else ''}", "^e", self.several))
        if self.all and "trash" in src.can:
            found.append((f"Delete {len(chosen)}" if len(chosen) > 1 else "Delete", "delete", False))
        if "new" in src.can:
            found += [("New", "^n", False)] + ([("Paste", "^v", False)] if self.ui.clip else [])
        return found

    # ---------- the mouse ----------
    def mouse(self, tiles, row, col, what, view, inside):
        if what in ("up", "down"):
            if tiles and self.box is not None:
                self.sel, self.scroll = self.box.turn(self.scroll, self.ui.fits, what == "down")
            return False
        on = self.box.hit(row, col) if tiles and inside and self.box is not None else None
        tile = tiles[on] if on is not None else None
        if what == "double" and self.aimed is not None:
            which, self.aimed = self.aimed, None
            tile = next((t for t in tiles if t.id == which), tile)      # the box of the first click
            return self.open(tile) if tile and not self.several else False
        if on is not None:
            self.sel = on
        real = tile is not None and tile.real and "several" in self.src.can
        if what == "ctrl" or what == "click" and self.several:
            if real:
                if what == "ctrl" and not self.many and self.anchor and self.anchor != tile.id:
                    self.many = {self.anchor}            # the one that a click chose before
                self.many ^= {tile.id}
            elif what == "ctrl" and tile is None:
                self.wants = "empty"                     # a mouse with one button
        elif what == "click":
            self.many, self.anchor = set(), tile.id if real else None
        elif what == "right" and not self.src.picks:
            if not (tile is not None and tile.id in self.many):
                self.many = set() if not self.several else self.many
            self.wants = "line" if tile is not None and tile.real else "empty"
        self.aimed = tile.id if what == "click" and tile is not None else None
        return False

    def menu(self, here):
        """The menu of the right button. Gives back the key that does what was chosen in it."""
        ui, wants, self.wants = self.ui, self.wants, ""
        many = [t for t in self.all if t.id in self.many]
        thing = self.src.thing(here, many if here and here.id in self.many and len(many) > 1 else ()) if wants == "line" else self.src.here(ui, bool(many))
        if thing is None:
            return None
        self.wish.clear()
        thing.more["wish"] = self.wish
        self.do(ui.context, thing)
        wish, self.wish = self.wish[:], []
        if "all" in wish:
            self.many = {t.id for t in self.all if t.real}
        if "none" in wish:
            self.many = set()
        for w in wish:
            if w in ("name", "size", "date", "classic", "boxes"):
                from .app import save_settings
                ui.settings["folder order" if w in ("name", "size", "date") else "folders"] = w
                save_settings(ui.settings)
                self.stale = True
        return "enter" if "open" in wish else None

    # ---------- the keys ----------
    def open(self, tile):
        """True when something was chosen and the window can close."""
        if tile is None:
            return False
        if tile.kind == "back":
            self.press("^b", [], None, 1)
            return False
        if tile.kind == "use":
            self.result = self.src.path
            return True
        if self.src.picks and tile.kind != "folder":
            if self.src.picks in ("file", "any"):
                self.result = tile.path
                return True
            return False
        self.ui.msg, self.ui.details = "", None
        found = []

        def enter():
            found.append(self.src.open(self.ui, tile))
        self.do(enter)
        if found and isinstance(found[0], Source):
            self.go(found[0])
        else:
            self.buf = ""
        return False

    def press(self, k, tiles, here, view):
        ui, src = self.ui, self.src
        words = self.buf.lower().strip()
        chosen = [t for t in self.all if t.id in self.many] or ([here] if here and here.real else [])
        paths = [t.path for t in chosen if t.path]
        if k in ("esc", "^c") and not ui.leaves(self.buf):
            self.buf = ""
        elif k == "f1":
            outside(ui, ui.page, "Help for this folder", HELP)
        elif k == "esc" and (self.many or self.several) and not ui.on_back:
            self.many, self.several = set(), False
        elif k == "esc":
            return not self.back()
        elif k == "place":
            return True
        elif k == "^b":
            above = src.up()
            if above is None:
                return not self.back()
            if self.trail and self.trail[-1][0].key() == above.key():
                self.back()
            else:
                self.go(above)
        elif k == "^e" and "several" in src.can:
            self.several = not self.several
            self.many = self.many if self.several else set()
        elif k == "^a" and "several" in src.can:
            self.many = {t.id for t in self.all if t.real}
        elif k == " " and not self.buf and "several" in src.can and here and here.real:
            self.many ^= {here.id}
        elif k == "?" and not self.buf:
            outside(ui, ui.page, "Help for this folder", HELP)
        elif k.startswith("tool") and k[4:].isdigit():
            self.do(src.tool[int(k[4:])][1], ui, chosen)
        elif k == "delete" and "trash" in src.can:
            if not chosen:
                ui.say("Choose a file or folder first, with the arrows or a click.", bad=True)
            else:
                self.do(src.delete, ui, chosen)
        elif k in ("^c", "^x", "^r") and ("copy" if k != "^r" else "rename") in src.can:
            if not paths:
                ui.say("Choose a file or folder first, with the arrows or a click.", bad=True)
            elif k == "^r":
                from .files import rename
                self.do(rename, ui, here.path if here and here.real else paths[0])
            else:
                from .files import take
                take(ui, "copy" if k == "^c" else "move", paths)
                self.many = set()
        elif k == "^c":
            return True
        elif k == "^n" and "new" in src.can:
            from .files import new
            self.do(new, ui, None, src.path)
        elif k == "^v" and "paste" in src.can:
            from .files import paste
            name = outside(ui, paste, ui, src.path)
            self.stale = True
            if name:
                self.buf, self.land = "", name
        elif k == "enter" and self.buf.strip():
            return self.typed(self.buf.strip(), words, tiles, here)
        elif k == "enter":
            return self.open(here)
        elif k in ("up", "down", "left", "right", "pgup", "pgdn", "home", "end") and not (k in ("left", "right") and self.buf):
            if tiles:
                sel = self.box.move(k, view)
                if sel is None:
                    ui.look_up()
                else:
                    self.sel = sel
            elif k == "up":
                ui.look_up()
        elif len(k) == 1 or k in ("backspace", "left", "right"):
            self.buf = ui.after_key(k, self.buf)
            self.sel = 0 if len(k) == 1 else self.sel
        return False

    def typed(self, text, words, tiles, here):
        """Enter after something was typed: open what fits, go to a folder, or do what a sentence says."""
        ui, src = self.ui, self.src
        self.buf = ""
        path = getattr(src, "path", None) or getattr(ui, "folder", None) or os.path.expanduser("~")
        if words.isdigit() and 0 < int(words) <= len(self.all) and self.classic:
            return self.open(self.all[int(words) - 1])
        if text == "L" and not src.picks:
            self.do(ui.linux_shell)                     # in this folder
            return False
        if not src.picks and getattr(src, "path", None) and is_program(text, path):
            self.do(ui.run_linux, text)
            return False
        if is_a_path(text):
            where = os.path.normpath(os.path.join(path, os.path.expanduser(text)))
            if os.path.isdir(where):
                self.go(src.at(where))
            elif os.path.isfile(where):
                if src.picks in ("file", "any"):
                    self.result = where
                    return True
                self.go(src.at(os.path.dirname(where)))
                self.land = os.path.basename(where)
            else:
                ui.say(f"There's no file or folder called {text}.", bad=True)
        elif words == "back":
            return not self.back()
        elif words == "help":
            outside(ui, ui.page, "Help for this folder", HELP)
        elif here is not None and words not in WORDS:
            return self.open(here)
        elif src.picks or words in ("menu", "home", "exit", "quit"):
            ui.pending = text
            return True
        else:
            self.do(ui.handle_text, text)
        return False


def is_a_path(text):
    return text in ("~", "..", "/") or bool(re.match(r"(/|~/|\.\.?/)", text)) and " " not in text.replace("\\ ", "")


def is_program(text, folder):
    """./hello.sh: is that something to run in this folder? On a drive from Windows every file is marked as a program, so its
    beginning counts, too: that of a script or of a program."""
    if not text.startswith("./"):
        return False
    try:
        words = shlex.split(text)
        name = os.path.join(folder, words[0])
        if len(words) != 1 or not os.path.isfile(name) or not os.access(name, os.X_OK):
            return False
        with open(name, "rb") as f:
            return f.read(4).startswith((b"#!", b"\x7fELF"))
    except PermissionError:                             # it may be run, but not read
        return True
    except (OSError, ValueError):
        return False


def listed(ui, src, **more):
    """Show a Source for a job. It is made again after a change, also when a job from its menu asks for that."""
    while True:
        try:
            return show(ui, src, **more)
        except Again:
            continue

