"""The look of j++: one frame that every screen uses.

From top to bottom: who and where you are, a status panel (messages and errors show inside
it), the screen's own content, the input box and the keys. Everything is made of
text, so it works in PuTTY. theme.py has the colours and characters.
"""
import curses
import errno
import getpass
import os
import re
import signal
import socket
import sys
import termios
import textwrap
import time

from . import system, theme
from .form import Back
from .theme import S, asc
from .things import Thing, about


def clean(text):
    """Text that is safe to draw: tabs opened up, colour codes and control characters gone."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", asc(text)).expandtabs(4)
    return "".join(ch if ch.isprintable() else " " for ch in text)


def window_gone():
    """Was the window closed, or the connection cut? Then no key comes any more. No terminal at all is something else (a test)."""
    try:
        termios.tcgetattr(0)
    except termios.error as e:
        return e.args[0] == errno.EIO
    return False


def shorten(text, width):
    """Cut at a whole word, with dots, when it doesn't fit."""
    if len(text) <= width:
        return text
    room = max(1, width - len(S["dots"]))
    cut = text[:room]
    if not text[room].isspace() and " " in cut[room // 2:]:
        cut = cut[:cut.rindex(" ")]
    return cut.rstrip(" ,;:-" + S["dot"] + S["dots"]) + S["dots"]


# Words that work on every screen.
WORDS = {"back", "menu", "home", "help", "undo", "search", "exit", "quit", "details", "mouse on", "mouse off", "lock",
         "unlock", "theme", "actions"}
# "No services have failed." has a word of trouble in it and is none.
GOOD_NEWS = re.compile(r"(no(?! (such|space|route|permission|access|memory))|nothing|none|0)\b[^:,]{0,50}$", re.I)
# Letters that work like a key: type it, then Enter.
LETTERS = {"L": "Linux shell", "A": "actions", "U": "undo", "Q": "exit j++", "/": "search",
           "?": "help for this screen"}

KEYS = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
        curses.KEY_ENTER: "enter", curses.KEY_BACKSPACE: "backspace", curses.KEY_NPAGE: "pgdn",
        curses.KEY_PPAGE: "pgup", curses.KEY_HOME: "home", curses.KEY_END: "end", curses.KEY_F1: "f1",
        curses.KEY_MOUSE: "mouse", curses.KEY_RESIZE: "resize", curses.KEY_BTAB: "btab", curses.KEY_DC: "delete"}
CHARS = {"\n": "enter", "\r": "enter", "\x7f": "backspace", "\b": "backspace", "\t": "tab"}
# What PuTTY and others send for keys that curses doesn't know under the name "xterm".
CODES = {"[A": "up", "[B": "down", "[C": "right", "[D": "left", "OA": "up", "OB": "down", "OC": "right", "OD": "left",
         "[H": "home", "[F": "end", "OH": "home", "OF": "end", "[1~": "home", "[7~": "home", "[4~": "end", "[8~": "end",
         "[5~": "pgup", "[6~": "pgdn", "[3~": "delete", "[Z": "btab", "[11~": "f1", "[[A": "f1", "OP": "f1",
         "OM": "enter", "Oj": "*", "Ok": "+", "Ol": "+", "Om": "-", "On": ".", "Oo": "/", "OX": "="}
CODES.update({"O" + chr(ord("p") + n): str(n) for n in range(10)})          # the number pad

# Keys at the bottom that can be clicked, and the key each one stands for.
CLICKS = {"Esc": "esc", "Enter": "enter", "?": "?", "Q": "Q", "L": "L", "A": "A", "U": "U", "/": "/", "Tab": "tab",
          "PgUp PgDn": "pgdn", "^C": "^c", "^X": "^x", "^V": "^v", "^R": "^r", "^N": "^n", "Del": "delete"}

MOVES = ("up", "down", "pgup", "pgdn", "home", "end")
FORM_HELP = ("This form has all the questions of the job together. Nothing changes before you say yes.\n\n"
             "Enter: keeps the answer and goes to the next question. After the last one you see everything once more.\n"
             "Esc: goes one question back. On the first question it leaves the form.\n"
             "A list: use the arrows, or type the number or a part of the name, and press Enter.\n"
             "Grey text: the usual answer. Enter takes it, Tab lets you change it.\n"
             "Left and Right: move through what you typed. Only Backspace deletes.\n"
             "Passwords: only dots show. Leave a new password empty and j++ makes a strong one.\n"
             "Mouse: click on a question to go there. In a list, one click chooses and a double click takes it.\n"
             "Ctrl+C: stops.")

SMALLEST = (18, 50)      # rows, columns
WIDEST = 132             # boxes don't get wider than this together


class Item:
    def __init__(self, num, title, body="", kind="", data=None, mark="", accent=None):
        self.num, self.title, self.body, self.kind, self.data = num, title, body, kind, data
        self.mark, self.accent = mark, accent

    @property
    def key(self):
        """The key that opens it: the numbers of the keyboard from left to right, so 0 comes after 9."""
        return "" if self.num is None else "1234567890-="[self.num - 1] if self.num <= 12 else str(self.num)


class Screen:
    """What to show: numbered cards. Item 0 is always the status panel."""

    def __init__(self, crumbs, lead, items, status="health", note="", legend=False, accent=None):
        self.crumbs, self.lead = crumbs, lead
        self.items = [Item(None, "status", kind="status")] + items
        self.status, self.note, self.legend = status, note, legend
        self.accent = accent or "green"
        self.show = []            # lines to show as they are, like a piece of a settings file
        self.sel = 1 if items else 0
        self.scroll = 0
        self.cols = 1             # cards next to each other, filled in when it is drawn


class Place(str):
    """A click on a name in the line at the top, like Home or Security. It leaves a list, a page or a form the way
    the typed word "home" does, so a job is never cut off halfway. crumbs: where to go."""

    def __new__(cls, crumbs):
        place = super().__new__(cls, "home")
        place.crumbs = list(crumbs)
        return place


class Here(Place):
    """A job on a list or page opened a screen of its own, like "What's wrong?". What lies above that screen closes."""

    def __new__(cls):
        return super().__new__(cls, [])


class Ui:
    """Drawing, keys and questions. App adds what the choices do."""

    def __init__(self, scr):
        self.scr = scr
        self.buf = ""
        self.prefill = ""            # what the next page starts with in its line: SQL that was typed before the database was open
        self.back = 0                # how far the pointer stands from the end of what is typed
        self.msg, self.msg_bad, self.details = "", False, None
        self.pending = None          # text typed on a page or list, for the main loop
        self.heard = []              # the last texts that j++ showed. What they say to type works in every window
        self.refused = None
        self.backdrop = None         # (title, rows, status, top right) drawn instead of the screen
        self.form = None             # the questions of the job that runs now
        self.walk = None             # what it asks them with
        self.purpose = ""            # what somebody just said yes to
        self.went_back = False       # the last question was left with Esc, not with a no
        self.hushed = False           # while j++ only looks for names (lookup.quietly), nothing is drawn
        self.patient = False         # may a timer say that it takes a moment? Only on a real screen
        self.acted_at = 0            # when a number did something at once
        self.regions, self.hot, self.spots, self.left = {}, [], [], 1
        self.aim = None              # the arrows are on the line at the top: which name of self.spots is chosen
        self.lines = []              # which line of a list each row on the screen is
        self.stack = []
        self.mouse = True
        self.clicked = (0, 0, None)
        self.last_click, self.waiting = (0, 0, 0), []       # waiting: clicks that came together with another one
        self.pointer = (0, 0)        # where the mouse was with the last click
        self.refill = None           # (title, answers) of the form that a list came from, when it is made again
        self.after = None            # what to show again when a list is made anew, after a job from its menu
        self.colours = theme.Colours()
        self.simple = False          # only the 8 standard colours

    # ---------- curses setup ----------
    def setup_curses(self):
        curses.curs_set(1)
        self.scr.keypad(True)
        self.start_colours()
        self.set_mouse(self.mouse)
        self.scr.timeout(1000)
        signal.signal(signal.SIGALRM, self.still_busy)
        self.patient = True
        self.plain_keypad()

    def plain_keypad(self):
        """Let the number pad send digits. curses asks PuTTY for special codes instead, and then even
        Num Lock turns into another key."""
        try:
            self.scr.refresh()
            os.write(sys.__stdout__.fileno(), b"\x1b>")
        except (curses.error, OSError, ValueError):
            pass

    def start_colours(self):
        self.colours.start(self.simple)
        self.scr.bkgd(" ", self.colours.at("text", "base"))

    def at(self, fg="text", bg="base", bold=False):
        return self.colours.at(fg, bg, bold)

    def set_mouse(self, on):
        try:
            if on:
                curses.mousemask(curses.BUTTON1_PRESSED | curses.BUTTON3_PRESSED | curses.BUTTON_CTRL |
                                 getattr(curses, "BUTTON4_PRESSED", 0) |
                                 getattr(curses, "BUTTON5_PRESSED", 0))
                curses.mouseinterval(0)          # j++ sees a double click itself, so one click shows at once
            else:
                curses.mousemask(0)
        except curses.error:
            pass

    def soon(self, seconds=0.0):
        """When nothing new is on the screen after so many seconds, say that it goes on (still_busy). 0: never mind."""
        if self.patient:
            signal.setitimer(signal.ITIMER_REAL, seconds)

    def still_busy(self, *_):
        """In the box where somebody types, so nobody thinks that Enter did nothing."""
        try:
            if not curses.isendwin():
                H, W = self.scr.getmaxyx()
                room = min(W - 2 - self.left * 2, WIDEST) - 6
                self.put(H - 3, self.left + 4, shorten(asc("One moment\u2026"), room).ljust(room), self.at("soft", "panel"))
                self.scr.refresh()
        except curses.error:
            pass

    def getkey(self):
        """A key as text: "a", "up", "enter", "esc", "^c"... None when a second passed without one."""
        self.soon()
        k = self.next_key()
        if k:
            self.soon(0.4)
        return k

    def next_key(self):
        if self.waiting:
            self.clicked = self.waiting.pop(0)
            return "mouse"
        k = self._key()
        if k is None:
            return None
        at, self.acted_at = self.acted_at, 0
        if k == "enter" and time.monotonic() - at < 1.5:
            return ""                # the number before it did the job already, so this Enter isn't for the new screen
        return k

    def _key(self):
        try:
            k = self.scr.get_wch()
        except curses.error:
            if window_gone():
                raise SystemExit(1) from None       # else it would ask again at once, for ever, with nobody there
            return None
        except KeyboardInterrupt:
            return "^c"
        if k == curses.KEY_MOUSE:
            return self._events()
        if isinstance(k, int):
            return KEYS.get(k, "")
        if k == "\x1b":
            return self._code()
        if k in CHARS:
            return CHARS[k]
        return "^" + chr(ord(k) + 96) if ord(k) < 32 else k

    def _next(self):
        try:
            k = self.scr.get_wch()
            return k if isinstance(k, str) else ""
        except (curses.error, KeyboardInterrupt):
            return ""

    def _code(self):
        """The rest of a key that starts with Esc. Unknown ones do nothing, so they never end up as text."""
        self.scr.timeout(40)
        try:
            code = self._next()
            if not code:
                return "esc"
            if code == "O":
                code += self._next()
            elif code == "[":
                while len(code) < 40:
                    ch = self._next()
                    code += ch
                    if not ch or ("@" <= ch <= "~" and code != "[["):
                        break
                if code == "[M":                            # a mouse report in the old style
                    b, x, y = [ord(self._next() or " ") - 32 for _ in range(3)]
                    return self._mouse(b, x, y, b & 3 != 3)
                m = re.fullmatch(r"\[<(\d+);(\d+);(\d+)([Mm])", code)
                if m:
                    return self._mouse(*map(int, m.groups()[:3]), m.group(4) == "M")
            return CODES.get(code, "")
        finally:
            self.scr.timeout(1000)

    def _mouse(self, button, x, y, down):
        what = {64: "up", 65: "down"}.get(button) or ({0: "click", 2: "right", 16: "right"}.get(button) if down else None)
        if not what:
            return ""
        self.clicked = (y - 1, x - 1, self.twice(what, y - 1, x - 1))
        return "mouse"

    def _events(self):
        """The clicks ncurses read. Over a slow line both clicks of a double click can come at once, and then
        it tells about them only once, and gives the newest one first."""
        found = []
        while len(found) < 8:
            try:
                _, x, y, _, b = curses.getmouse()
            except curses.error:
                break
            right = b & curses.BUTTON3_PRESSED or b & curses.BUTTON1_PRESSED and b & curses.BUTTON_CTRL       # Ctrl and a click: for a mouse with one button
            what = "up" if b & getattr(curses, "BUTTON4_PRESSED", 0) else "down" if b & getattr(curses, "BUTTON5_PRESSED", 0) else \
                "right" if right else "click" if b & curses.BUTTON1_PRESSED else None
            if what:
                found.insert(0, (y, x, what))
        self.waiting += [(y, x, self.twice(what, y, x)) for y, x, what in found]
        if not self.waiting:
            return ""
        self.clicked = self.waiting.pop(0)
        return "mouse"

    def twice(self, what, y, x):
        """Two clicks at the same place, shortly after each other, are a double click. A third one starts again."""
        now = time.monotonic()
        then, row, col = self.last_click
        again = what == "click" and row == y and abs(col - x) < 2 and now - then < 0.6
        self.last_click = (now, y, x) if what == "click" and not again else (0, 0, 0)
        return "double" if again else what

    def getclick(self):
        """(row, column, what) for a mouse event. what: click, double, right, up, down or None."""
        found, self.clicked = self.clicked, (0, 0, None)
        return found

    # ---------- pieces ----------
    def wrap(self, text, width):
        out = []
        for line in clean_lines(text):
            out.extend(textwrap.wrap(line, max(width, 5), break_on_hyphens=False) or [""])
        return out or [""]

    def edge(self, w, border, left=(), right=()):
        """The top of a box, with pieces of text set into the line."""
        fill = w - 4 - sum(len(t) for t, _ in left) - sum(len(t) for t, _ in right)
        if fill < 0 and right:
            return self.edge(w, border, left)
        return [(S["tl"] + S["h"], border), *left, (S["h"] * fill, border), *right, (S["h"] + S["tr"], border)]

    def box(self, w, left, lines, border, right=(), fill="panel"):
        """Rows of a box; each row is a list of (text, attr). A line is text or a list of (text, attr)."""
        inner, plain = w - 4, self.at("text", fill)
        rows = [self.edge(w, border, left, right)]
        for ln in lines:
            parts = [(ln, plain)] if isinstance(ln, str) else ln
            used = sum(len(t) for t, _ in parts)
            rows.append([(S["v"], border), (" ", plain), *parts, (" " * (inner - used + 1), plain), (S["v"], border)])
        rows.append([(S["bl"] + S["h"] * (w - 2) + S["br"], border)])
        return rows

    def caps(self, keys, width):
        """The keys at the bottom: (key, what it does, a shorter word). Short words and then fewer keys
        when there is no room."""
        cap, word = self.at("white", "cap", True), self.at("faint")
        keys = [(asc(k[0]), k[1], k[-1]) for k in keys]

        def size(gap=1):
            return sum(len(k) + len(t) + 3 + gap for k, t, _ in keys) - gap
        for n in reversed(range(len(keys))):
            if size() > width:
                keys[n] = (keys[n][0], keys[n][2], keys[n][2])
        for least in ("Q", asc("\u2191\u2193\u2190\u2192"), "U", "PgUp PgDn", "A", "/", "?"):
            if size() > width and keys[0][0] != least:       # Esc and L stay as long as possible
                keys = [k for k in keys if k[0] != least]
        while len(keys) > 1 and size() > width:
            keys.pop(-2)
        gap = " " * (2 if size(2) <= width else 1)
        row = []
        for k, t, _ in keys:
            row += [(f" {k} ", cap), (f" {t}{gap}", word)]
        return row

    def put(self, y, x, text, attr=0):
        H, W = self.scr.getmaxyx()
        if y < 0 or y >= H or x >= W:
            return
        text = text[:max(0, W - x - (1 if y == H - 1 else 0))]
        try:
            self.scr.addstr(y, x, text, attr)
        except curses.error:
            pass

    def draw_row(self, y, row, x=1):
        for text, attr in row:
            self.put(y, x, text, attr)
            x += len(text)

    # ---------- the frame ----------
    def title_right(self):
        """Where Linux commands run, longest first; the first that fits is shown."""
        home = os.path.expanduser("~")
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = "?"
        cwd = "~" + cwd[len(home):] if home != "/" and (cwd + "/").startswith(home + "/") else cwd
        return [cwd, ""]

    def badge(self):
        """A short word that must be seen everywhere, like LOOK ONLY."""
        return ""

    def header(self, w):
        now = time.localtime()
        part = "morning" if 5 <= now.tm_hour < 12 else "afternoon" if 12 <= now.tm_hour < 18 else "evening"
        left = [(" j++ ", self.at("dark", "green", True)), (f"  Good {part}, ", self.at("soft")),
                (clean(getpass.getuser()), self.at("text", bold=True))]
        if self.badge():
            left += [("  ", 0), (f" {self.badge()} ", self.at("dark", "yellow", True))]
        host, clock = clean(socket.gethostname()), time.strftime("%H:%M", now)
        day = f"{time.strftime('%a', now)} {now.tm_mday} {time.strftime('%b', now)}"
        used = sum(len(t) for t, _ in left)
        for more in ([host, day, clock], [host, clock], [clock]):
            tail = asc(" \u00b7 ".join(more))
            if used + len(tail) + 2 <= w:
                head = [(tail[:len(more[0])], self.at("green")), (tail[len(more[0]):], self.at("faint"))]
                return left + [(" " * (w - used - len(tail)), 0)] + head
        return left

    def where(self):
        """The names of the screens that a list, a page or a question belongs to."""
        return self.stack[-1].crumbs if self.stack else ["j++"]

    def is_place(self, crumbs):
        """Is there a screen with this address? App knows."""
        return False

    def path(self, crumbs, w, right, accent):
        """Home > Upkeep > Services, with something short on the right. A click on a name goes there: self.spots says
        where the names stand, as (from, to, crumbs). self.aim: the one that the arrows chose."""
        parts = [(clean(n), list(crumbs[:i + 1])) for i, n in enumerate(["Home"] + list(crumbs[1:]))]
        gap = f" {S['sep']} "
        while len(parts) > 2 and len(gap.join(n for n, _ in parts)) > w:       # Home stays, the names after it make room
            hidden = 2 if parts[1][0] == S["dots"] else 1
            if len(parts) == hidden + 1:
                break
            parts[1:hidden + 1] = [(S["dots"], parts[hidden][1])]
        names, at, self.spots = [n for n, _ in parts], 0, []
        for name, to in parts:
            if self.is_place(to):
                self.spots.append((at, at + len(name), to))
            at += len(name) + len(gap)
        text = gap.join(names[:-1]) + (gap if len(names) > 1 else "")
        last = shorten(names[-1], max(5, w - len(text)))
        room = w - len(text) - len(last) - 2
        side = next((t for t in map(clean, right) if len(t) <= room), "")
        row = [(text, self.at("faint")), (last, self.at(accent, bold=True))]
        if self.aim is not None and self.spots:
            self.aim = min(self.aim, len(self.spots) - 1)
            a, b, whole = *self.spots[self.aim][:2], text + last
            row = [(whole[:a], self.at("faint")), (whole[a:b], self.at("text", "lift", True)), (whole[b:], self.at("faint"))]
        return row + [(" " * (room + 2 - len(side)), 0), (side, self.at("faint"))]

    def status_base(self, status):
        """[(text, "ok" | "warn" | "bad" | "plain")] for the status panel. App fills this in."""
        return []

    def meters(self):
        """[(name, percent)] for the bars. App fills this in."""
        return []

    def bars(self, width):
        """Disk, memory and processor as thin bars, in one row."""
        found = [(n, p) for n, p in self.meters() if p is not None]
        if not found:
            return None
        each = (width - 3 * (len(found) - 1)) // len(found)
        row = []
        for n, (name, percent) in enumerate(found):
            size = max(4, each - len(name) - 7)
            full = min(size, max(1 if percent else 0, round(percent * size / 100)))
            tone = "red" if percent > system.BUSY else "green"
            text = f" {percent}%"
            pad = each - len(name) - 1 - size - len(text)
            row += [("   ", self.at("text", "panel"))] if n else []
            row += [(name + " ", self.at("soft", "panel")), (S["full"] * full, self.at(tone, "panel")),
                    (S["rest"] * (size - full), self.at("track", "panel")),
                    (text + " " * pad, self.at("red" if percent > system.BUSY else "text", "panel", percent > system.BUSY))]
        return row

    def status_rows(self, status, w, selected=False, most=6, bars=True):
        """The status panel. One line when there is nothing more to say, a box when there is."""
        base = self.status_base(status) or [("", "plain")]
        (head, mood), rest = base[0], base[1:]
        lines = []
        meters = self.bars(w - 4) if bars and not isinstance(status, list) else None
        short = [(f"{n} {p}%", "red" if p > system.BUSY else "soft") for n, p in self.meters()[:2] if p is not None] if not meters and not isinstance(status, list) else []
        head = clean(head)
        if len(head) > w - 10:                               # too long for the edge: it goes inside
            lines += [[(ln, self.at("text", "panel"))] for ln in self.wrap(head, w - 4)]
            head = {"bad": "Something needs attention"}.get(mood, "Status")
        for text, kind in rest:
            tint = {"ok": "green", "bad": "red"}.get(kind, "soft")
            lines += [[(ln, self.at(tint, "panel"))] for ln in self.wrap(text, w - 4)]
        if meters:
            lines.append(meters)
        bad = mood == "bad"
        if self.msg:
            bad = bad or self.msg_bad
            attr = self.at("red" if self.msg_bad else "teal", "panel", self.msg_bad)
            rows = self.wrap(self.msg, w - 4)
            lines = lines[:max(0, most - min(2, len(rows)))]        # there is always room for the message
            room = max(1, most - len(lines))
            if len(rows) > room:
                self.details = self.details or ("Message", self.msg, None)
                rows = rows[:room]
                rows[-1] = rows[-1][:w - 40] + asc("\u2026 Type details to read it all.")
            elif self.details:
                rows[-1:] = self.wrap(rows[-1] + " Type details to read it all.", w - 4)
            lines += [[(ln, attr)] for ln in rows]
        border = self.at("green" if selected else "red" if bad else "line", bold=selected)
        tone = {"ok": "green", "bad": "red", "warn": "yellow"}.get(mood, "blue")
        dot = [(f" {S[mood] if mood in ('ok', 'bad') else S['on']} ", self.at(tone, bold=True))] if head else []
        left = dot + [(head + " ", self.at("red" if mood == "bad" else "text", bold=True))] if dot else []
        for text, tint in short:                              # a small window has no room for the bars
            piece = [(f"{S['dot']} " if left else " ", self.at("faint")), (f"{text} ", self.at(tint, bold=tint == "red"))]
            if sum(len(t) for t, _ in left + piece) <= w - 4:
                left += piece
        up = system.uptime()
        side = [(f" up {up} ", self.at("faint"))] if up and not isinstance(status, list) else []
        if bars and mood == "bad" and not isinstance(status, list):
            side = [(" type fix, then Enter ", self.at("yellow"))]
        if not lines:
            row = self.edge(w, border, left, side)
            return [[(S["h"] * 2, border)] + row[1:-1] + [(S["h"] * 2, border)]]
        return self.box(w, left, lines[:max(1, most)], border, side)

    def frame(self, crumbs, body, lead="", status="health", selected=False, prompt="", buf="", keys=None,
              scroll=0, focus=None, color=None, right=None, hidden=False, accent="green", cards=False,
              buttons=None, hint="", cursor=None):
        """Draw a whole screen. Returns (scroll, row where the body starts, body rows that fit).

        body: rows, or a function (width, height) that gives rows. cards: a screen with cards. The input box is
        always right above the keys. buttons: [(key, text, colour)] instead of it, right under the question.
        cursor: a function that says where in the body somebody types, as (row, column)."""
        self.soon()
        self.scr.erase()
        H, W = self.scr.getmaxyx()
        self.hot = []
        if self.aim is not None:                             # the arrows are on the line at the top
            keys = [("\u2190\u2192", "choose"), ("Enter", "go there"), ("\u2193", "down again", "down"), ("Esc", "back")]
        if H < SMALLEST[0] or W < SMALLEST[1]:
            self.put(0, 0, "Make the window a bit bigger for j++ (at least 50 x 18).")
            self.scr.refresh()
            return 0, 0, 1
        w = min(W - 2, WIDEST) if cards else W - 2
        x = (W - w) // 2
        self.left = x
        small, roomy = H < 23, H >= 30
        gap = [[]] if roomy else []
        lead = clean(lead)
        rows = [self.header(w)]
        side = list(right or self.title_right())
        if lead and len(lead) + 22 + len(f" {S['sep']} ".join(crumbs)) <= w:
            side, lead = [lead], ""
        rows += [self.path(crumbs, w, side, accent)]
        self.hot += [(len(rows) - 1, x + a, x + b, ("place", to)) for a, b, to in self.spots]
        if lead:
            rows.append([(shorten(lead, w), self.at("soft"))])
        rows += gap
        foot = 4 + (1 if roomy else 0)
        status_top = len(rows)
        rows += self.status_rows(status, w, selected, most=max(1, min(6, H - foot - len(rows) - 8)),
                                 bars=cards and not small) + gap
        top = len(rows)
        for y, row in enumerate(rows):
            self.draw_row(y, row, x)
        view = max(1, H - foot - top)
        if callable(body):
            body, focus = body(w, view)
        if focus:
            if focus[0] < scroll:
                scroll = focus[0]
            elif focus[1] >= scroll + view:
                scroll = focus[1] - view + 1
        scroll = max(0, min(scroll, len(body) - view))
        for n in range(view):
            if scroll + n < len(body):
                self.draw_row(top + n, body[scroll + n], x)
        if len(body) > view:                                 # where you are in a long list
            size = max(1, view * view // len(body))
            at = round(scroll * (view - size) / (len(body) - view))
            for n in range(view):
                on = at <= n < at + size
                self.put(top + n, min(W - 1, x + w), S["full"] if on else S["v"], self.at("faint" if on else "line"))
        at = self.input_box(min(H - foot, top + len(body)) if buttons else H - 4, x, w, prompt, buf, color, buttons, hint)
        col, stands_for = x, None
        for n, (text, _) in enumerate(self.caps(keys or self.keybar(), w)):
            if n % 2 == 0:                                   # a key, and then what it does
                stands_for = CLICKS.get(text.strip())
            self.hot.append((H - 1, col, col + len(text), ("key", stands_for)))
            col += len(text)
        self.draw_row(H - 1, self.caps(keys or self.keybar(), w), x)
        typing = cursor and cursor()
        if typing:
            at = (top + typing[0] - scroll, x + typing[1])
        try:
            curses.curs_set(0 if hidden or self.aim is not None or buttons and not typing else 1)
            self.scr.move(*at)
        except curses.error:
            pass
        self.scr.refresh()
        self.status_at = (status_top, top - 1 - len(gap))
        return scroll, top, view

    def pressed(self):
        """What a mouse click means: (row, column, what). A click on a key at the bottom or on a button
        is given back as that key, in what: ("key", key). A click on a name in the line at the top: ("place", crumbs)."""
        y, x, what = self.getclick()
        self.pointer = (y, x)
        if what in ("click", "double"):
            does = self.under(y, x)
            if does and (does[0] != "place" or what == "click"):       # the second click of a double click goes nowhere else
                return y, x, does
        return y, x, what

    def under(self, y, x):
        """The key, the button or the name in the line at the top that is there, or None."""
        return next((does for row, x0, x1, does in self.hot if row == y and x0 <= x < x1), None)

    def after_key(self, k, buf):
        """What is typed, after one more key. The arrows only move the pointer, and only Backspace deletes."""
        self.back = min(self.back, len(buf))
        at = len(buf) - self.back
        if k == "left":
            self.back = min(len(buf), self.back + 1)
        elif k == "right":
            self.back = max(0, self.back - 1)
        elif k == "backspace":
            buf = buf[:max(0, at - 1)] + buf[at:]
        elif len(k) == 1 and k.isprintable():
            buf = buf[:at] + k + buf[at:]
        return buf

    def in_view(self, typed, room):
        """(the part of a typed text that fits, where the pointer stands in it)."""
        self.back = min(self.back, len(typed))
        at, dots = len(typed) - self.back, S["dots"]
        if len(typed) <= room:
            return typed, at
        start = min(len(typed) - room, max(0, at - room // 2))
        shown = typed[start:start + room]
        shown = dots + shown[len(dots):] if start else shown
        return shown[:-len(dots)] + dots if start + room < len(typed) else shown, at - start

    def input_box(self, y, x, w, prompt, buf, color, buttons, hint):
        """The box to type in, or buttons for a yes-or-no question. Returns where the cursor goes."""
        if buttons:
            row = []
            for key, text, tone in buttons:
                start = x + sum(len(t) for t, _ in row)
                row += [(f" {key} ", self.at("dark", tone, True)), (f" {text} ", self.at("text", "lift", True)), ("   ", 0)]
                self.hot.append((y + 1, start, start + len(key) + len(text) + 4, ("key", key.lower())))
            self.draw_row(y + 1, row, x)
            return y + 1, x
        tone = color or "green"
        border = self.at(color or "line", bold=bool(color))
        fill = "panel"
        room = w - 7
        shown, at = self.in_view(buf, room)
        line = [(">", self.at(tone, fill, True)), (" ", self.at("text", fill))]
        if buf or not hint:
            line += [(shown, self.at("text", fill, True))]
        else:
            line += [(shorten(clean(hint), room), self.at("faint", fill))]
        left = [(f" {shorten(clean(prompt), w - 8)} ", self.at(tone, bold=True))] if prompt else []
        for n, r in enumerate(self.box(w, left, [line], border)):
            self.draw_row(y + n, r, x)
        return y + 1, x + 4 + at

    def keybar(self):
        """The keys of a screen with cards: [(key, what it does)]."""
        n = len(self.stack[-1].items) - 1 if self.stack else 0
        home = len(self.stack) < 2
        last = max(self.stack[-1].items, key=lambda it: it.num or 0).key if n > 1 else ""
        keys = [("1" + ("…" if last in "0-=" else "-") + last if last not in ("", "1") else "Enter", "open"), ("A", "actions")]
        keys += [("/", "search", "find"), ("U", "undo"), ("?", "help"), ("L", "Linux shell", "Linux")]
        return keys + ([] if home else [("Esc", "back")]) + [("Q", "exit")]

    # ---------- cards ----------
    def card_line(self, item):
        """([texts, longest first], colour) for the line under a card's name. None: use its description."""
        return None

    def build(self, scr, w, room):
        """The cards of a screen. Returns rows and {item number: where it is}."""
        top = []
        if scr.note:
            top += [[(ln, self.at("yellow"))] for ln in self.wrap(scr.note, w)]
        top += [[(clean(ln)[:w], self.at("red", bold=True) if ln.startswith(">") else self.at("soft"))] for ln in scr.show]
        items = list(enumerate(scr.items))[1:]
        if not items:
            return top + [[("Nothing here yet.", self.at("faint"))]], {}
        whole = any(it.kind not in ("area", "sub", "option", "more", "favorites", "pin", "call") for _, it in items)     # text that must be read
        areas = len(self.stack) == 1
        if w >= 74:
            cols = 4 if areas else 2 if whole or len(items) < 3 else 3
        else:
            cols = 2 if w >= 48 and not whole else 1
        gap = 2 if w >= 100 or areas else 1
        cw = (w - gap * (cols - 1)) // cols
        widths = [cw + (n < (w - gap * (cols - 1)) % cols) for n in range(cols)]
        scr.cols = cols
        under = []                   # nothing that changes with the chosen card stands under them, only what the marks mean
        if scr.legend and any(it.mark for _, it in items):
            under = [[(asc(f"{S['dag']} asks first   {S['ddag']} can't be undone: type the name to go ahead"), self.at("faint"))]]
        # As much text on the cards as fits on the screen, but at least one line.
        for most, airy in ([(99, False)] if whole else [(3, True), (3, False), (2, True), (2, False), (1, False)]):
            rows, regions = self.lay_out(items, scr, widths, gap, most, len(top), airy)
            air = [[]] if under and most > 1 else []
            if len(top) + len(rows) + len(air + under) <= room:
                under = air + under
                break
        else:                        # a line or two too long: the last cards show only their name
            for few in range(1, 1 if whole else (len(items) + cols - 1) // cols):
                small, places = self.lay_out(items, scr, widths, gap, most, len(top), airy, few)
                if len(top) + len(small) <= room:
                    rows, regions = small, places
                    break
        spare = room - len(top) - len(rows)
        return top + rows + (under[:spare] if spare > 0 else []), regions

    def lay_out(self, items, scr, widths, gap, most, start, airy=False, few=0):
        """few: so many rows at the end have cards with only a name."""
        rows, regions, cols = [], {}, len(widths)
        for k in range(0, len(items), cols):
            if airy and k and cols > 1:
                rows.append([])
            group = items[k:k + cols]
            words = 0 if few and k // cols >= (len(items) - 1) // cols + 1 - few else most
            drawn = [self.card(it, cw, scr.sel == i, it.accent or scr.accent, words)
                     for cw, (i, it) in zip(widths, group)]
            tallest = max(len(lines) for _, lines, _, _ in drawn)
            boxes, x0 = [], 0
            for cw, (i, it), (left, lines, border, right) in zip(widths, group, drawn):
                fill = "lift" if scr.sel == i else "panel"
                boxes.append(self.box(cw, left, lines + [""] * (tallest - len(lines)), border, right, fill))
                regions[i] = (start + len(rows), start + len(rows) + tallest + 1, x0, x0 + cw)
                x0 += cw + gap
            for line in range(tallest + 2):
                row = []
                for n, b in enumerate(boxes):
                    row += ([(" " * gap, 0)] if n else []) + b[line]
                rows.append(row)
        return rows, regions

    def card(self, it, cw, on, accent, most):
        """The pieces of one card: (left of the edge, lines, border colour, right of the edge)."""
        fill = "lift" if on else "panel"
        border = self.at(accent if on else "line", bold=on)
        left = [(f" {it.key} ", self.at("dark", accent, True))] if it.num is not None else []
        room = cw - 3                                       # the space on the right may be used too
        name = self.at(accent if on else "white", fill, True)
        lines = [[(ln, name)] for ln in self.wrap(it.title, room)]
        state = self.card_line(it) if most else None
        if state:
            texts, tone = state
            whole = [t for t in map(clean, texts) if len(t) + 2 <= room - 1] or \
                [t for t in map(clean, texts) if len(t) + 2 <= room]
            if whole:
                lines.append([(S["on"] + " ", self.at(tone, fill)), (whole[0], self.at("soft", fill))])
            else:
                lines.append([(shorten(clean(texts[-1]), room), self.at("soft", fill))])
            if most > 1 and cw >= 23:
                more = self.wrap(it.body, room - 1)
                if len(more) >= most:
                    more = more[:most - 2] + [shorten(" ".join(more[most - 2:]), room - 1)]
                lines += [[(ln.strip(" " + S["dot"]), self.at("faint", fill))] for ln in more]
        elif it.body and most:
            body = self.wrap(it.body, room)
            if len(body) > most:
                body = body[:most - 1] + [shorten(" ".join(body[most - 1:]), room)]
            lines += [[(ln, self.at("soft", fill))] for ln in body]
        mark = it.mark.strip()
        right = [(f" {mark} ", self.at("red" if mark == S["ddag"] else "yellow", bold=True))] if mark else []
        return left, lines, border, right

    def draw(self, prompt=None, buf=None, color=None, keys=None, hint=""):
        if self.hushed:
            return
        scr = self.stack[-1]
        if self.backdrop:                    # a folder is open: keep it on the screen
            crumbs, rows, status, side = self.backdrop
            self.frame(crumbs, rows, "", status, prompt=prompt or "", buf=buf or "", keys=keys, color=color, right=side, hint=hint)
            return
        found = {}

        def body(w, room):
            rows, regions = self.build(scr, w, room)
            found.update(regions)
            focus = regions.get(scr.sel)
            if focus and scr.sel <= scr.cols:
                focus = (0, focus[1])        # at the first cards, also show the note above them
            return rows, focus[:2] if focus else None
        scr.scroll, top, view = self.frame(
            self.where() if prompt else scr.crumbs, body, scr.lead, scr.status, scr.sel == 0, prompt, self.buf if buf is None else buf, keys,
            scr.scroll, None, color, accent=scr.accent, cards=True, hint=hint)
        if not found:
            return
        self.regions = {0: self.status_at + (0, 999)}
        for k, (r0, r1, x0, x1) in found.items():
            if r1 >= scr.scroll and r0 < scr.scroll + view:
                self.regions[k] = (top + r0 - scr.scroll, top + r1 - scr.scroll, x0, x1)

    # ---------- messages ----------
    def say(self, text, bad=False):
        """A short message, shown inside the status box."""
        self.heard = [*self.heard[-7:], text]
        self.msg, self.msg_bad, self.details = system.one(text), bad, None
        if self.stack:
            self.draw()

    def fail(self, title, text="", command=None, why=None):
        """Something went wrong. The reason shows in the status box; "details" shows all of it."""
        if self.refused:                 # it was never tried, so the reason says it all
            self.say(self.refused, bad=True)
            return
        lines = [ln.strip() for ln in clean_lines(text) if ln.strip()]
        short = title
        if lines:
            telling = [ln for ln in lines if any(w in ln.lower() for w in
                       ("error", "fail", "emerg", "denied", "cannot", "can't", "unable", "invalid", "not "))]
            short = f"{title}: {why or (telling or lines)[0]}"
        self.msg, self.msg_bad = short, True
        self.details = (title, text, command) if len(lines) > 1 else None
        self.draw()

    def show_details(self):
        if not self.details:
            self.say("There's nothing more to show.")
            return
        title, text, command = self.details
        self.msg, self.details = "", None
        self.page(title, text, command)

    # ---------- full-size text, lists and questions ----------
    def _crumbs(self, title):
        here = self.where()
        return here if len(here) > 1 and here[-1] == title else here + [title]      # never the same name twice

    def look_up(self):
        """The Up arrow at the very top: on to the line with Home > Security > ..., and first to Home."""
        self.aim = 0 if len(self.spots) > 1 else None        # on the home screen there is nowhere to go

    def climb(self, k):
        """A key while the arrows are on the line at the top. Gives back "" when it was for that line, the Place where
        somebody wants to go, or the key itself. Every other key leaves the line and does what it always does."""
        if self.aim is None or k in (None, "", "resize"):
            return k
        if k in ("left", "right"):
            self.aim = max(0, min(len(self.spots) - 1, self.aim + (1 if k == "right" else -1)))
            return ""
        if k == "up":
            return ""
        chosen, self.aim = self.aim, None
        if k == "down":
            return ""
        return Place(self.spots[chosen][2]) if k == "enter" and chosen < len(self.spots) else k

    def leaving(self):
        """Somebody clicked on a name in the line at the top, but the job had another list or question. It counts as Esc.
        A yes or no before a change is still asked, and a text is still shown."""
        return isinstance(self.pending, Place)

    def _mouse_key(self, k):
        """(key, row, what): a click on a key at the bottom or on a button counts as that key. "place": somebody clicked
        on a name in the line at the top, so what is open has to close. The main loop then goes there."""
        k = self.climb(k)
        if isinstance(k, Place):
            self.pending, self.msg, self.details = k, "", None
            return "place", 0, None
        if k != "mouse":
            return k, 0, None
        y, _, what = self.pressed()
        if isinstance(what, tuple) and what[0] == "place":
            self.pending, self.msg, self.details = Place(what[1]), "", None
            return "place", y, None
        if isinstance(what, tuple):
            return (what[1] or "", y, None) if what[0] == "key" else ("", y, None)
        return "mouse", y, what

    KEY_HELP = {
        "page": ("This screen shows text.\n\nArrows, PgUp and PgDn: scroll. Home and End: go to the start or the end.\n"
                 "Esc: go back.\n"
                 "Mouse: a line about something, like a person or a service, can be chosen with a click. A double click "
                 "opens it, and the right button shows what you can do with it.\n"
                 "The input box works here too. Type \"back\", plain English like \"restart nginx\", or any Linux command, "
                 "and press Enter."),
        "list": ("This screen is a list to pick from.\n\nArrows and Enter: pick a line.\nMouse: one click chooses a line, a double click picks it, "
                 "and the right button shows what you can do with it.\n"
                 "Type its number and press Enter: picks that line.\nType part of a name: shows only the lines that fit.\n"
                 "Esc: go back without picking.\n"
                 "The input box works here too: plain English or a Linux command that fits no line runs when you press "
                 "Enter."),
    }

    def help_here(self, kind):
        self.page("Help for this screen", self.KEY_HELP[kind] + "\n\nFor the whole guide, type help and press Enter.")

    def page(self, title, text, command=None, status="health", things=None):
        """Text to read. Typing works here too: Enter sends it to the main screen.

        things: what the lines are about, for the right mouse button (things.about). Those lines can be
        chosen with a click. One Thing: the whole page is about that."""
        top, buf, sel, wants, aimed = self.returning(title, 0), self.prefill, None, "", None
        self.prefill = ""
        self.heard = [*self.heard[-7:], str(text)[:4000]]
        raws = clean_lines(text)
        things = getattr(text, "things", None) if things is None else things
        whole = things if isinstance(things, Thing) else None

        def thing(n):
            return whole if n is None else about(things, n, raws[n])
        while True:
            W = self.scr.getmaxyx()[1]
            lines, whose = [], []
            for n, raw in enumerate(raws):
                lines += [raw] if len(raw) <= W - 3 else \
                    textwrap.wrap(raw, W - 3, subsequent_indent="  ", replace_whitespace=False,
                                  drop_whitespace=False) or [""]
                whose += [n] * (len(lines) - len(whose))
            keys = [("\u2191\u2193", "scroll"), ("PgUp PgDn", "page"), ("?", "help"),
                    ("Esc", f"back {S['dot']} {len(lines)} line" + ("s" if len(lines) != 1 else ""))]
            if sel is not None:
                keys = [("Enter", "open")] + keys[1:]
            top, first, view = self.frame(self._crumbs(title), [self.text_row(ln) if whose[j] != sel else self.chosen_row(ln, W - 2)
                                                                for j, ln in enumerate(lines)],
                                          f"$ {command}" if command else "", status, buf=buf, keys=keys, scroll=top)
            if wants:
                on, how, wants = sel if wants != "empty" else None, wants, ""
                (self.open_thing if how == "open" else self.context)(thing(on), title, top)
                buf, self.prefill, sel = self.prefill or buf, "", None if self.prefill else sel
                if self.pending:
                    break
                continue
            k, y, what = self._mouse_key(self.getkey())
            if k in (None, "", "resize"):
                continue
            if k == "enter" and sel is not None and not buf.strip():
                wants = "open"
            elif k == "enter":
                if buf.strip() and buf.strip().lower() != "back":
                    self.pending = buf
                break
            if k == "?" and not buf:
                if not title.startswith("Help"):
                    self.help_here("page")
            elif k in ("esc", "^c"):
                if not buf:
                    break
                buf = ""
            elif k == "down":
                top += 1
            elif k == "up" and not top:
                self.look_up()
            elif k == "up":
                top = max(0, top - 1)
            elif k == "pgdn" or (k == " " and not buf):
                top += view
            elif k == "pgup":
                top = max(0, top - view)
            elif k == "home":
                top = 0
            elif k == "end":
                top = len(lines)
            elif k == "mouse":
                top = max(0, top - 3) if what == "up" else top + 3 if what == "down" else top
                j = y - first + top
                on = whose[j] if first <= y < first + view and 0 <= j < len(whose) else None
                on = on if on is not None and not whole and thing(on) else None
                if what in ("click", "right"):
                    sel = on
                if what == "right":
                    wants = "line" if on is not None else "empty"
                elif what == "double" and aimed is not None:
                    sel, wants = aimed, "open"
                aimed = on if what == "click" else None
            else:
                buf = self.after_key(k, buf)
            if self.pending:
                break

    def chosen_row(self, line, width):
        return [(line[:width].ljust(width), self.at("text", "lift", True))]

    # ---------- the menu of the right mouse button ----------
    def context(self, thing, title="", at=0):
        """Show what can be done with a thing, or with nothing in particular. App knows what that is."""

    def open_thing(self, thing, title="", at=0):
        """A double click on something in a page."""

    def returning(self, title, usual):
        """After a job from the menu, the list it was started from is made again. Go on where it was."""
        if not self.after:
            return usual
        (was, at, self.msg, self.msg_bad, self.details), self.after = self.after, None
        return at if was == title else usual

    def copy_out(self, text):
        """Let somebody take a text along to another program. The terminal is asked to put it on the clipboard. Not
        every terminal does so, or tells, so the text also stands alone on the screen, to drag over with the mouse."""
        import base64
        self.set_mouse(False)
        try:
            self.scr.erase()
            H, W = self.scr.getmaxyx()
            self.put(0, 0, shorten("To copy it: drag over the text below with the left mouse button.", W - 1), self.at("green", bold=True))
            self.put(1, 0, shorten("PuTTY copies it when you let go. In other windows: Ctrl+Shift+C.", W - 1), self.at("soft"))
            lines = [text[n:n + W - 1] for n in range(0, len(text), W - 1)][:max(1, H - 6)] or [""]     # without a frame, so nothing else gets copied
            for n, ln in enumerate(lines):
                self.put(3 + n, 0, clean(ln))
            self.put(min(H - 1, 4 + len(lines)), 0, shorten("Any key goes back.", W - 1), self.at("faint"))
            self.scr.refresh()
            if not os.environ.get("TERM", "").startswith("linux") and len(text) < 50000:
                try:
                    os.write(sys.__stdout__.fileno(), b"\x1b]52;c;" + base64.b64encode(text.encode()) + b"\x07")
                except (OSError, ValueError):
                    pass
            while True:
                k = self.getkey()
                if k and k not in ("resize", "mouse"):
                    return
        finally:
            self.set_mouse(self.mouse)

    def popup(self, y, x, title, lines):
        """A small menu at the mouse, over what is on the screen. lines: [(text, mark)]. Returns a number or None."""
        H, W = self.scr.getmaxyx()
        wide = min(W - 4, max([len(clean(t)) + 2 * bool(m) for t, m in lines] + [len(clean(title)) + 2]) + 4)
        view = min(len(lines), H - 3)
        top, left = max(0, min(y, H - view - 3)), max(1, min(x + 1, W - wide - 2))
        sel, first = 0, 0
        border = self.at("green", "panel", True)
        while True:
            first = max(min(first, sel), sel - view + 1)
            rows = [[(S["tl"] + S["h"], border), (f" {shorten(clean(title), wide - 6)} ", self.at("text", "panel", True))]]
            rows[0].append((S["h"] * (wide - 1 - sum(len(t) for t, _ in rows[0])) + S["tr"], border))
            for n in range(first, first + view):
                text, mark = clean(lines[n][0]), lines[n][1].strip()
                on = n == sel
                fill = "lift" if on else "panel"
                text = shorten(text, wide - 4 - 2 * bool(mark))
                rows.append([(S["v"], border), ((S["sel"] if on else " ")[:1], self.at("green", fill, True)),
                             (text, self.at("soft" if n == len(lines) - 1 and not on else "text", fill, on)),
                             (f" {mark}" if mark else "", self.at("red" if mark == S["ddag"] else "yellow", fill, True)),
                             (" " * (wide - 3 - len(text) - 2 * bool(mark)), self.at("text", fill)), (S["v"], border)])
            rows.append([(S["bl"] + S["h"] * (wide - 2) + S["br"], border)])
            for n, row in enumerate(rows):
                self.draw_row(top + n, row, left)
            self.put(H - 1, 0, " " * W)
            self.draw_row(H - 1, self.caps([("\u2191\u2193", "move"), ("Enter", "start"), ("Esc", "close the menu", "close")], W - 2), self.left)
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self.scr.refresh()
            k = self.getkey()
            if k in ("esc", "^c", "resize"):
                return None
            if k == "mouse":
                my, mx, what = self.getclick()
                n = my - top - 1 + first
                inside = left < mx < left + wide - 1 and 0 < my - top <= view
                if what in ("up", "down"):
                    sel = max(0, min(len(lines) - 1, sel + (1 if what == "down" else -1)))
                elif what in ("click", "double") and inside:
                    return n
                elif what == "right" and inside:
                    sel = n
                elif what and not (top <= my <= top + view + 1 and left <= mx < left + wide):
                    if what == "right" or what == "click" and (self.under(my, mx) or ("",))[0] == "place":
                        self.waiting.insert(0, (my, mx, what))       # a menu for something else, or a way out
                    return None
            elif k == "enter":
                return sel
            elif k in MOVES:
                sel = {"up": (sel - 1) % len(lines), "down": (sel + 1) % len(lines), "home": 0, "pgup": 0}.get(k, len(lines) - 1)
            elif k and len(k) == 1:                         # the first letter of a line
                fits = [n for n, (t, _) in enumerate(lines) if t.lower().startswith(k.lower())]
                sel = next((n for n in fits if n > sel), fits[0] if fits else sel)

    def text_row(self, line):
        """A line of a page, with a little colour where it helps reading."""
        if line.startswith("## "):
            return [(line[3:], self.at("green", bold=True))]
        if line.startswith("$ "):
            return [(line, self.at("teal"))]
        m = re.match(r"([A-Z][A-Za-z' ,-]{2,24}[:?])(\s.*)", line)      # "Numbers: press 1 to 9..." in the help
        if m:
            return [(m.group(1), self.at("blue", bold=True)), (m.group(2), 0)]
        from .doctor import harmless
        if harmless(line) or GOOD_NEWS.match(line.strip()):         # every healthy server writes these
            return [(line, self.at("faint") if harmless(line) else 0)]
        if re.search(r"\b(error|failed|failure|emerg|crit|denied|fatal)\b", line, re.I):
            return [(line, self.at("red"))]
        if re.search(r"\bwarn(ing)?\b", line, re.I):
            return [(line, self.at("yellow"))]
        return [(line, 0)]

    # Words in a list that say how something is doing, when they stand in a column of their own.
    STATES = {"active": "green", "running": "green", "on": "green", "enabled": "green", "failed": "red",
              "exited": "faint", "inactive": "faint", "dead": "faint", "off": "faint", "disabled": "faint",
              "done": "faint", "crashing": "red", "starting": "yellow", "stopping": "yellow", "not known": "faint", "stopped": "red",
              "good": "green", "problem": "red", "waiting": "yellow"}

    def pick_rows(self, shown, items, sel, tint=None, heads=None):
        """A numbered list as rows, with the chosen line marked. tint(i) gives the colour of an item's name.
        heads: {item number: heading above it}. self.lines says which line each row belongs to."""
        w = self.scr.getmaxyx()[1] - 2
        rows, self.lines = [], []
        head, seen = None, None
        for j, i in enumerate(shown):
            if heads:
                head = max((n for n in heads if n <= i), default=None)
                if head is not None and head != seen:
                    if rows:
                        rows.append([])
                        self.lines.append(None)
                    rows.append([(clean(heads[head]), self.at("green", bold=True))])
                    self.lines.append(None)
                    seen = head
            on = j == sel
            fill = "lift" if on else "base"
            text = clean(items[i])
            text = (text if len(text) <= w - 6 else text[:w - 6 - len(S["dots"])] + S["dots"]).ljust(w - 6)
            attr = self.at((tint and tint(i)) or "text", fill, on)
            row = [((S["sel"] if on else " ")[:1], self.at("green", fill, True)), (f"{i + 1:>3}  ", self.at("faint", fill))]
            m = re.search(r"(?<=\s\s)(\w+)(?=\s\s)", text)
            if m and m.group(1) in self.STATES:
                row += [(text[:m.start()], attr), (m.group(1), self.at(self.STATES[m.group(1)], fill)),
                        (text[m.end():], self.at("soft", fill))]
            else:
                name, gap, rest = text.partition("  ")
                row += [(name, attr), (gap + rest, self.at("soft", fill))] if not tint else [(text, attr)]
            rows.append(row)
            self.lines.append(j)
        return rows or [[("Nothing in this list fits. Enter runs what you typed, Backspace changes it.",
                          self.at("faint"))]]

    def choose(self, title, items, hint="", status="health", heads=None, start=0, things=None, toggle=None):
        """Numbered list. Type a number or part of a name, then Enter. Returns an index or None.
        hint: something to know about the list, under its title. things: what the lines are about, for the right
        mouse button (things.about). toggle: what one click or Enter does with a line, and then the list stays open."""
        if self.leaving():
            return None
        start = min(self.returning(title, start), max(0, len(items) - 1))
        buf, sel, scroll, wants, aimed = "", start, max(0, start - 2), "", None
        plain = [clean(t).lower() for t in items]
        while True:
            typed = buf.lower().strip()
            shown, meant = fitting(plain, typed)
            if meant is not None:
                sel = shown.index(meant)
            sel = max(0, min(sel, len(shown) - 1))
            rows = self.pick_rows(shown, items, sel, heads=heads)
            at = self.lines.index(sel) if sel in self.lines else 0
            above = at - 1 if at and self.lines[at - 1] is None else at
            keys = [("\u2191\u2193", "move"), ("Enter", "add or remove" if toggle else "pick"), ("PgUp PgDn", "page")]
            keys += [("Tab", "next group")] if heads and len(heads) > 1 else []
            scroll, top, view = self.frame(
                self._crumbs(title), rows, hint, status, buf=buf, scroll=scroll, focus=(above, at),
                keys=keys + [("?", "help"), ("Esc", "back")])
            if wants:                        # the right button, with the line under it chosen by now
                wants, on = "", shown[sel] if wants == "line" and shown else None
                self.context(about(things, on), title, sel if on is None else on)
                if self.pending:
                    return None
                continue
            k, y, what = self._mouse_key(self.getkey())
            if k in (None, "", "resize"):
                continue
            if k == "place":
                return None
            if toggle and k == "enter" and shown and buf.strip() not in LETTERS:
                toggle(shown[sel])
                continue
            if k in ("esc", "^c"):
                if not buf or k == "^c":
                    return None
                buf = ""
            elif k == "?" and not buf:
                self.help_here("list")
                if self.pending:
                    return None
            elif k == "enter":
                same = [i for i, t in enumerate(plain) if typed and t.split("  ")[0].strip() == typed]
                if same or meant is not None:
                    return (same or [meant])[0]
                if typed.isdigit() and not shown:
                    self.say(f"There's no {typed} in this list.", bad=True)
                    buf = ""
                elif typed == "back":
                    return None
                elif typed and (typed in WORDS or buf.strip() in LETTERS or not shown):
                    self.pending = buf
                    return None
                elif shown:
                    return shown[sel]
            elif k == "up" and sel <= 0:
                self.look_up()
            elif k in MOVES:
                sel = self.moved(k, sel, len(shown), view)
            elif k in ("tab", "btab") and heads and shown:
                here = shown[sel]
                stops = [j for j, i in enumerate(shown) if j == 0 or
                         max((n for n in heads if n <= i), default=0) != max((n for n in heads if n <= shown[j - 1]), default=0)]
                later = [j for j in stops if j > shown.index(here)] if k == "tab" else [j for j in stops if j < sel][-1:]
                sel = later[0] if later else 0
                scroll = max(0, self.lines.index(sel) - 1) if sel in self.lines else 0
            elif k == "mouse":
                n = y - top + scroll
                on = self.lines[n] if top <= y < top + view and 0 <= n < len(self.lines) else None
                if what == "up":
                    sel = max(0, sel - 3)
                elif what == "down":
                    sel += 3
                elif toggle and what in ("click", "double") and on is not None:
                    if what == "click":                 # the second click of a double click changes nothing back
                        sel = on
                        toggle(shown[on])
                elif what == "double" and aimed is not None and aimed < len(shown):
                    return shown[aimed]      # the line of the first click, also when the list moved a bit
                elif what and on is not None:
                    sel = on
                    buf = "" if typed.isdigit() else buf
                aimed = on if what == "click" else None
                if what == "right":
                    wants = "line" if on is not None else "empty"
            else:
                buf = self.after_key(k, buf)
            if k in MOVES and typed.isdigit():
                buf = ""                     # the arrows take over from the number

    def moved(self, k, sel, count, view):
        """The chosen line after an arrow or a page key."""
        return max(0, min(count - 1, {"down": sel + 1, "up": sel - 1, "pgdn": sel + view, "pgup": sel - view,
                                      "home": 0, "end": count - 1}[k]))

    # ---------- a form: all questions of a job together ----------
    def fill_in(self, form, came_back=False):
        """Ask everything a job needs on one screen. True when it is filled in, False to stop."""
        if self.leaving():
            return False
        key, sel, scroll, buf, aimed = form.fields[-1].key, None, 0, None, None
        self.msg, self.details = "", None

        def move(step):
            nonlocal key, sel, buf
            n = min(max(0, at + step), len(form.fields) - 1)
            key, sel, buf = form.fields[n].key, None, None

        def go_on():
            """To the next question that isn't answered. True when there is none."""
            nonlocal key, sel, buf
            form.settle()
            now = next((n for n, f in enumerate(form.fields) if f.key == key), 0)
            left = [f for f in form.fields[now + 1:] + form.fields[:now + 1] if not form.answers[f.key].done]
            if not left:
                if not form.refusal:
                    return True
                self.say_here(form.refusal, True)
                return False
            key, sel, buf = left[0].key, None, None
            return False
        if not came_back and go_on():
            return True
        while True:
            at = next((n for n, f in enumerate(form.fields) if f.key == key), 0)
            field = form.fields[at]
            key, answer = field.key, form.answers[field.key]
            pick = field.kind == "pick"
            if buf is None:
                buf, self.back = answer.text, 0
                if answer.why:
                    self.say_here(answer.why, True)
            plain = [clean(t).lower() for _, t in field.pairs]
            shown, meant = fitting(plain, buf) if pick else ([], None)
            if sel is None:
                sel = next((j for j, i in enumerate(shown) if answer.done and field.pairs[i][0] == answer.value), 0)
            if meant is not None:
                sel = shown.index(meant)
            sel = max(0, min(sel, len(shown) - 1))
            spot, lines = [None], []

            def body(w, view):
                rows, focus = self.form_rows(form, field, buf, shown, sel, w, view, spot, lines)
                return rows, focus
            last = not any(not form.answers[f.key].done for f in form.fields if f is not field) and not form.later()
            keys = [("Enter", "check it" if last else "next question", "next")]
            if pick:
                keys = [("\u2191\u2193", "choose")] + keys
            elif field.default and not buf:
                keys.append(("Tab", "change it"))
            back = "one question back" if at else "back"
            done = sum(form.answers[f.key].done for f in form.fields)
            scroll, top, view = self.frame(
                self._crumbs(form.title), body, "", [("Fill in the form. Nothing changes before you say yes" if self.scr.getmaxyx()[1] >= 72 else "Nothing changes before you say yes", "plain")], scroll=scroll,
                buttons=[("Enter", "Check it" if last else "Next question", "green"), ("Esc", back[0].upper() + back[1:], "yellow")],
                right=[f"{done} of {len(form.fields) + len(form.later())} filled in", ""], keys=keys + [("^C", "stop"), ("Esc", back, "back")],
                cursor=lambda: spot[0])
            k, y, what = self._mouse_key(self.getkey())
            if k in (None, "", "resize"):
                continue
            if k in ("^c", "place"):
                return False
            if k == "mouse":
                n = y - top + scroll
                hit = lines[n] if top <= y < top + view and 0 <= n < len(lines) else None
                if what in ("up", "down"):
                    if pick:
                        sel = self.moved(what, sel, len(shown), 3)
                elif what in ("click", "double") and hit and hit[0] == "field" and hit[1] != at:
                    key, sel, buf = form.fields[hit[1]].key, None, None
                elif what == "click" and hit and hit[0] == "option":
                    sel = shown.index(hit[1]) if hit[1] in shown else sel
                    buf, aimed = "" if buf.strip().isdigit() else buf, (key, hit[1])
                elif what == "double" and pick and aimed and aimed[0] == key:
                    self.msg = ""
                    form.take(field, choice=aimed[1])
                    if go_on():
                        return True
                continue
            if k == "esc" and pick and buf:
                buf, sel = "", None
            elif k in ("esc", "btab") or k == "up" and (not pick or sel == 0):
                self.msg = ""
                if at:
                    move(-1)
                elif k == "esc":
                    return False
                elif k == "up":
                    self.look_up()
            elif k == "tab" and not pick and not buf and field.default:
                buf, self.back = field.default, 0
            elif k in ("enter", "tab") or k == "down" and not pick:
                self.msg = ""
                if pick:
                    if not shown:
                        self.say_here(f"Nothing in this list fits {buf.strip()}. Type something else, or use the arrows.", True)
                        buf = ""
                        continue
                    form.take(field, choice=shown[sel])
                else:
                    if field.kind == "path" and not buf.strip() and not field.default:
                        from . import files
                        found = files.pick(self, field.folder)
                        if self.pending:
                            return False
                        if not found:
                            continue
                        buf = found
                    if form.take(field, buf):
                        self.say_here(answer.why, True)
                        if field.kind == "secret":  # nobody can see what is wrong in it, so it starts again
                            buf = answer.text = ""
                        continue
                if go_on():
                    return True
            elif k in MOVES and pick:
                sel = self.moved(k, sel, len(shown), 8)
                buf = "" if buf.strip().isdigit() else buf
            elif k == "^u":
                buf = ""
                self.keep(form, field, buf)
            elif k == "?" and not buf and field.kind != "secret":
                self.page("Help for this form", FORM_HELP)
                if self.pending:
                    return False
            else:
                was, buf = buf, self.after_key(k, buf)
                if buf != was:
                    self.keep(form, field, buf)

    def keep(self, form, field, buf):
        """What is typed stays in the form, also when somebody first looks at another question."""
        if field.kind != "pick":
            answer = form.answers[field.key]
            answer.text, answer.done, answer.given, answer.why = buf, False, False, ""

    def say_here(self, text, bad=False):
        """A message for the next time the screen is drawn."""
        self.msg, self.msg_bad, self.details = system.one(text), bad, None

    def form_rows(self, form, field, buf, shown, sel, w, view, spot, lines):
        """The form as rows. Only the question that is asked now is open. lines: what each row is, for the mouse."""
        later = form.later()
        wide = min(max([len(clean(f.name)) for f in form.fields] + [len(clean(n)) for n in later] + [8]), 28)
        inner, col = w - 4, wide + 6
        room = inner - col
        rows, focus = [], (0, 0)
        lines.append(None)                                          # the edge of the box

        def text(words, tone="text", fill="panel", bold=False):
            return words, self.at(tone, fill, bold)
        for n, f in enumerate(form.fields):
            answer, name = form.answers[f.key], shorten(clean(f.name), wide)
            on = f is field
            mark, tone = (S["sel"], "green") if on else (S["ok"], "green") if answer.done else (" ", "faint")
            row = [text(f"{mark:<2}", tone, bold=True), text(f"{name:<{wide}}  ", "text" if on or answer.done else "soft", bold=on)]
            if not on:
                value = clean(form.shown(f))
                if value:
                    row.append(text(shorten(value, room)))
                elif answer.text:
                    row.append(text(shorten(asc("\u2022") * 8 if f.kind == "secret" else clean(answer.text), room), "yellow"))
                elif f.default:
                    row.append(text(shorten(clean(f.default), room), "faint"))
                rows.append(row)
                lines.append(("field", n))
                continue
            typed = asc("\u2022") * len(buf) if f.kind == "secret" else clean(buf)
            typed, at = self.in_view(typed, room - 1)
            empty = "" if typed or f.kind == "pick" else clean(f.default)
            spot[0] = (len(rows) + 1, 2 + wide + 4 + at)
            row += [text(typed, "text", "lift", True), text(shorten(empty, room - 1), "faint", "lift")]
            row.append(text(" " * (room - sum(len(t) for t, _ in row[2:])), "text", "lift"))
            focus = (len(rows), len(rows) + 1)
            rows.append(row)
            lines.append(("field", n))
            if f.kind == "path":
                note = f"{f.question} Enter without an answer shows a list."
            else:
                note = f.hint if f.kind == "pick" else f.question + (" You may leave this empty." if f.optional and not f.blank else "")
            for ln in self.wrap(note, inner - 4)[:3] if note else []:
                rows.append([text("    "), text(ln, "blue")])
                lines.append(("field", n))
            if f.kind == "pick":
                most = max(3, view - 2 - len(form.fields) - len(later) - (len(rows) - n - 1))
                first, digits = max(0, min(sel - most // 2, len(shown) - most)), max(2, len(str(len(f.pairs))))
                what, was = (f.key, len(shown), most), getattr(self, "form_top", (None, 0))
                if was[0] == what and was[1] <= sel < was[1] + most:         # the list only moves when it has to
                    first = was[1]
                self.form_top = (what, first)
                for j, i in enumerate(shown[first:first + most], first):
                    fill, here = ("lift", True) if j == sel else ("panel", False)
                    line = shorten(clean(f.pairs[i][1]), inner - 8 - digits)
                    head, gap, rest = line.partition("  ")
                    rows.append([text("    "), text(f"{S['sel'] if here else ' '} ", "green", fill, True), text(f"{i + 1:>{digits}}  ", "faint", fill),
                                 text(head, "text", fill, here), text(gap + rest, "soft", fill),
                                 text(" " * (inner - 8 - digits - len(line)), "text", fill)])
                    lines.append(("option", i))
                more = len(shown) - min(most, len(shown))
                if more or not shown:
                    rows[-1 if not shown else len(rows):] = [rows[-1]] * (not shown) + [
                        [text(" " * (8 + digits)), text(shorten(f"{more} more: use the arrows, or type part of the name" if more else "Nothing in this list fits", inner - 8 - digits), "faint")]]
                    lines.append(None)
            focus = (focus[0], len(rows))
        for name in later:
            rows.append([text("  "), text(shorten(clean(name), wide), "faint"), text(shorten("  (after the ones above)", room), "faint")])
            lines.append(None)
        lines.append(None)
        border = self.at("green", bold=True)
        return self.box(w, [(f" {shorten(clean(form.title), w - 8)} ", border)], rows, border), focus

    def ask(self, question, default="", secret=False, empty=False):
        """One typed answer. None means Esc; with empty=True just Enter gives an empty text."""
        if self.leaving():
            return None
        buf = ""
        while True:
            shown = asc("\u2022") * len(buf) if secret else buf
            keys = [("Enter", "go on" if buf else "use this" if default else "skip" if empty else "go on")]
            if default and not buf and not secret:
                keys.append(("Tab", "change it"))
            self.draw(prompt=question, buf=shown, color="yellow", hint=default, keys=keys + [("Esc", "back")])
            k, _, _ = self._mouse_key(self.getkey())
            if k in (None, "", "resize", "mouse"):
                continue
            typed = buf.strip()
            if k in ("esc", "^c", "place"):
                self.draw()
                return None
            if k == "enter":
                if typed == "?" and not secret:
                    self.say("Type the answer and press Enter. Esc goes one step back. Nothing changes before you say yes.")
                    buf = ""
                    continue
                if not typed and not default and not empty:
                    self.say("Type an answer and press Enter, or press Esc to go back.")
                    continue
                self.msg = ""
                return (buf if secret else typed) or default
            if k == "^u":
                buf = ""
            elif k == "up":
                self.look_up()
            elif k == "tab" and not buf and not secret:
                buf, self.back = default, 0
            else:
                buf = self.after_key(k, buf)

    def ready(self):
        """From here on a job does something. While j++ only looks for its questions, this ends the search."""

    def acted(self):
        """The job did something, so its form can't be changed any more."""
        if self.form:
            self.form.acted = True

    def confirm(self, title, lines, level, name=None, yes="Go ahead", no="Stop"):
        """The last question before a change, with everything from the form. Esc goes back to the form."""
        form = self.form if self.form and not self.form.acted else None
        self.went_back = False
        self.purpose = clean(title).rstrip("?")     # said again when the admin password is needed for it
        if self.sure(title, lines, level, name, yes, no, form.summary() if form else ()):
            self.acted()
            return True
        if form and self.went_back:
            raise Back
        return False

    def sure(self, title, lines, level, name=None, yes="Go ahead", no="Stop", told=()):
        """level 1: one key. level 2: red box, type the name (or 'yes'). told: [(question, answer)] to show first."""
        name = name or "yes"
        title, lines = system.one(title), [ln if ln.startswith((" ", "+", "-")) else system.one(ln) for ln in lines]
        buf, scroll = "", 0
        red = level >= 2
        tone = "red" if red else "yellow"
        mark = "" if not red else f"{S['ddag']} Can't be undone: " if not any("Undo puts all of it back" in ln for ln in lines) else f"{S['ddag']} Careful: "
        since, wide = time.monotonic(), max([len(clean(n)) for n, _ in told] + [0])
        returns = bool(told) and self.form is not None
        while True:
            w = self.scr.getmaxyx()[1] - 2
            body = []
            for n, answer in told:
                for i, ln in enumerate(self.wrap(answer, w - 6 - wide)):
                    body.append([("" if i else f"{clean(n)}", self.at("soft", "panel")), (" " * (wide + 2 - (0 if i else len(clean(n)))), self.at("text", "panel")),
                                 (ln, self.at("text", "panel", True))])
            body += [[]] if told else []
            text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", "\n".join(lines)).strip("\n")        # never two empty lines
            for text in text.split("\n"):
                for ln in self.wrap_code(text, w - 4):
                    kind = "green" if ln.startswith("+") else "red" if ln.startswith("-") else \
                        "teal" if ln.startswith(("    ", "This runs: ")) else "text"
                    body.append([(ln, self.at(kind, "panel"))])
            head = shorten(clean(mark + title), w - 8)
            rows = self.box(w, [(f" {head} ", self.at(tone, bold=True))], body or [""], self.at(tone, bold=True))
            scroll, _, view = self.frame(
                self._crumbs("Are you sure?"), rows, buf=buf, scroll=scroll, color=tone, accent=tone,
                prompt=f"Type {name} and Enter to go ahead" if red else "",
                buttons=None if red else [("Y", yes, "green"), ("N", no, "red")],
                keys=[("Enter", yes[0].lower() + yes[1:]), ("\u2191\u2193", "scroll"), ("Esc", "change it" if returns else no[0].lower() + no[1:])])
            k, _, what = self._mouse_key(self.getkey())
            if k == "enter" and time.monotonic() - since < 0.6:
                since = time.monotonic()     # it was meant for the screen before, or Enter is being held down
                continue
            if k in (None, "", "resize"):
                continue
            if k == "mouse":
                scroll = max(0, scroll + {"down": 3, "up": -3}.get(what, 0))
            elif k in ("down", "pgdn"):
                scroll += 1 if k == "down" else view
            elif k in ("up", "pgup"):
                scroll = max(0, scroll - (1 if k == "up" else view))
            elif k in ("esc", "^c", "place") or (not red and k in ("n", "N")):
                self.went_back = k not in ("^c", "place", "n", "N")
                self.say("Stopped. Nothing was changed.")
                return False
            elif not red:
                if k in ("y", "Y", "enter"):
                    break
            elif k == "enter":
                if buf.strip() == name:
                    break
                self.say("That didn't match, so nothing was run.", bad=True)
                return False
            else:
                buf = self.after_key(k, buf)
        self.draw()
        return self.may_change(title)

    def wrap_code(self, text, width):
        """Wrap a line but keep the spaces at its start, so previews of files stay readable."""
        text = clean(text)
        if len(text) <= width:
            return [text]
        if text[0] not in " +-@>":                 # a sentence, not a command or a piece of a file
            return textwrap.wrap(text, width, break_on_hyphens=False) or [""]
        return textwrap.wrap(text, width, subsequent_indent="    ", replace_whitespace=False,
                             drop_whitespace=False) or [""]

    def may_change(self, what=""):
        return True

    # ---------- moving around ----------
    def click(self, y, x):
        """The item under the mouse, or None."""
        for idx, (r0, r1, x0, x1) in self.regions.items():
            if r0 <= y <= r1 and x0 <= x - self.left < x1:
                return idx
        return None

    def move(self, key):
        """Arrow keys on the cards go where they point. They never leave the screen: only Esc goes back."""
        scr = self.stack[-1]
        last, sel, cols = len(scr.items) - 1, scr.sel, scr.cols
        if key == "right":
            sel = min(last, sel + 1)
        elif key == "left":
            sel = sel if sel < 2 else sel - 1
        elif key == "down":
            under = sel + cols
            sel = min(1, last) if sel == 0 else under if under <= last else \
                last if (sel - 1) // cols < (last - 1) // cols else sel
        elif key == "up":
            sel = sel - cols if sel > cols else 0
        scr.sel = sel


def fitting(plain, typed):
    """The lines of a list that fit what was typed, and the one that is meant when a number was typed.
    A number may also come after a word: "user", and then the 12 that stands before a line."""
    typed = typed.lower().strip().lstrip("/").strip()
    everything = list(range(len(plain)))
    if not typed:
        return everything, None
    if typed.isdigit() and 0 < int(typed) <= len(plain):
        return everything, int(typed) - 1
    shown = [i for i in everything if all(w in plain[i] for w in typed.split())]
    m = re.fullmatch(r"(.*?)\s*(\d+)", typed) if not shown else None
    if m:
        before = [i for i in everything if all(w in plain[i] for w in m.group(1).split())]
        if int(m.group(2)) - 1 in before:
            return before, int(m.group(2)) - 1
    return shown, None


def clean_lines(text):
    return [clean(ln) for ln in (text or "").replace("\r\n", "\n").split("\n")] or [""]
