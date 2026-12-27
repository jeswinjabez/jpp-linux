"""The look of j++: one frame that every screen uses.

From top to bottom: who and where you are, a status panel (messages and errors show inside
it), the screen's own content, the input box, suggestions and the keys. Everything is made
of text, so it works in PuTTY. theme.py has the colours and characters.
"""
import curses
import getpass
import os
import re
import socket
import sys
import textwrap
import time

from . import system, theme
from .theme import ACCENTS, S, asc


def clean(text):
    """Text that is safe to draw: tabs opened up, colour codes and control characters gone."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", asc(text)).expandtabs(4)
    return "".join(ch if ch.isprintable() else " " for ch in text)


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
         "look"}
# Capital letters that work like a key: type it, then Enter.
LETTERS = {"L": "Linux shell", "A": "actions", "U": "undo", "Q": "exit j++", "/": "search", "?": "help"}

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

SMALLEST = (18, 50)      # rows, columns
WIDEST = 132             # boxes don't get wider than this together


class Item:
    def __init__(self, num, title, body="", kind="", data=None, mark="", stub=False):
        self.num, self.title, self.body, self.kind, self.data = num, title, body, kind, data
        self.mark, self.stub = mark, stub


class Screen:
    """What to show: numbered cards. Item 0 is always the status panel."""

    def __init__(self, crumbs, lead, items, example="", status="health", note="", legend=False, accent=None):
        self.crumbs, self.lead, self.example = crumbs, lead, example
        self.items = [Item(None, "status", kind="status")] + items
        self.status, self.note, self.legend = status, note, legend
        self.accent = accent or (ACCENTS[status - 1] if isinstance(status, int) else "mauve")
        self.show = []            # lines to show as they are, like a piece of a settings file
        self.sel = 1 if items else 0
        self.scroll = 0
        self.cols = 1             # cards next to each other, filled in when it is drawn


class Ui:
    """Drawing, keys and questions. App adds what the choices do."""

    def __init__(self, scr):
        self.scr = scr
        self.buf = ""
        self.msg, self.msg_bad, self.details = "", False, None
        self.pending = None          # text typed on a page or list, for the main loop
        self.refused = None
        self.backdrop = None         # (title, rows, status, top right) drawn instead of the screen
        self.regions, self.hot, self.left = {}, [], 1
        self.stack = []
        self.mouse = True
        self.clicked = (0, 0, None)
        self.colours = theme.Colours()
        self.simple = False          # only the 8 standard colours

    # ---------- curses setup ----------
    def setup_curses(self):
        curses.curs_set(1)
        self.scr.keypad(True)
        self.start_colours()
        self.set_mouse(self.mouse)
        self.scr.timeout(1000)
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
                curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED |
                                 curses.BUTTON1_PRESSED | curses.BUTTON1_RELEASED |
                                 getattr(curses, "BUTTON4_PRESSED", 0) |
                                 getattr(curses, "BUTTON5_PRESSED", 0))
                curses.mouseinterval(250)
            else:
                curses.mousemask(0)
        except curses.error:
            pass

    def getkey(self):
        """A key as text: "a", "up", "enter", "esc", "^c"... None when a second passed without one."""
        try:
            k = self.scr.get_wch()
        except curses.error:
            return None
        except KeyboardInterrupt:
            return "^c"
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
        what = {64: "up", 65: "down"}.get(button) or ("click" if button == 0 and down else None)
        if not what:
            return ""
        now = time.monotonic()
        last = getattr(self, "last_click", (0, 0, 0))
        if what == "click" and last[1:] == (y, x) and now - last[0] < 0.5:
            what = "double"
        self.last_click = (now, y, x)
        self.clicked = (y - 1, x - 1, what)
        return "mouse"

    def getclick(self):
        """(row, column, what) for a mouse event. what: click, double, up, down or None."""
        if self.clicked[2]:
            found, self.clicked = self.clicked, (0, 0, None)
            return found
        try:
            _, x, y, _, b = curses.getmouse()
        except curses.error:
            return 0, 0, None
        if b & getattr(curses, "BUTTON4_PRESSED", 0):
            return y, x, "up"
        if b & getattr(curses, "BUTTON5_PRESSED", 0):
            return y, x, "down"
        if b & curses.BUTTON1_DOUBLE_CLICKED:
            return y, x, "double"
        if b & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED):
            return y, x, "click"
        return y, x, None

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

    def chips(self, texts, width, most=2, attr=None):
        """Texts as small pills, on as many lines as needed (at most `most`)."""
        attr = attr or self.at("soft", "chip")
        rows, row, used = [], [], 0
        for text in texts:
            pill = f" {clean(text)} "
            if self.colours.depth != 256:                    # without a background, brackets show where a pill ends
                pill = f"[{clean(text)}]"
            if used and used + 1 + len(pill) > width:
                rows.append(row)
                row, used = [], 0
                if len(rows) == most:
                    return rows
            if len(pill) <= width:
                row += ([(" ", 0)] if used else []) + [(pill, attr)]
                used += len(pill) + (1 if used else 0)
        return rows + ([row] if row else [])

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
        left = [(" j++ ", self.at("dark", "mauve", True)), (f"  Good {part}, ", self.at("soft")),
                (clean(getpass.getuser()), self.at("text", bold=True))]
        if self.badge():
            left += [("  ", 0), (f" {self.badge()} ", self.at("dark", "yellow", True))]
        host, clock = clean(socket.gethostname()), time.strftime("%H:%M", now)
        day = f"{time.strftime('%a', now)} {now.tm_mday} {time.strftime('%b', now)}"
        used = sum(len(t) for t, _ in left)
        for more in ([host, day, clock], [host, clock], [clock]):
            tail = asc(" \u00b7 ".join(more))
            if used + len(tail) + 2 <= w:
                head = [(tail[:len(more[0])], self.at("mauve")), (tail[len(more[0]):], self.at("faint"))]
                return left + [(" " * (w - used - len(tail)), 0)] + head
        return left

    def path(self, crumbs, w, right, accent):
        """Home > Upkeep > Services, with something short on the right."""
        names = [clean(n) for n in ["Home"] + list(crumbs[1:])]
        gap = f" {S['sep']} "
        while len(names) > 2 and len(gap.join(names)) > w:
            names = [S["dots"]] + names[2:]
        text = gap.join(names[:-1]) + (gap if len(names) > 1 else "")
        last = shorten(names[-1], max(5, w - len(text)))
        room = w - len(text) - len(last) - 2
        side = next((t for t in map(clean, right) if len(t) <= room), "")
        return [(text, self.at("faint")), (last, self.at(accent, bold=True)),
                (" " * (room + 2 - len(side)), 0), (side, self.at("faint"))]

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
            tone = "red" if percent >= 90 else "yellow" if percent >= 75 else "green"
            text = f" {percent}%"
            pad = each - len(name) - 1 - size - len(text)
            row += [("   ", self.at("text", "panel"))] if n else []
            row += [(name + " ", self.at("soft", "panel")), (S["full"] * full, self.at(tone, "panel")),
                    (S["rest"] * (size - full), self.at("track", "panel")),
                    (text + " " * pad, self.at("text", "panel"))]
        return row

    def status_rows(self, status, w, selected=False, most=6, bars=True):
        """The status panel. One line when there is nothing more to say, a box when there is."""
        base = self.status_base(status) or [("", "plain")]
        (head, mood), rest = base[0], base[1:]
        lines = []
        meters = self.bars(w - 4) if bars and not isinstance(status, list) else None
        if not meters and self.meters() and not isinstance(status, list):
            head += "".join(f" {S['dot']} {n} {p}%" for n, p in self.meters()[:2] if p is not None)
        tone = {"ok": "green", "bad": "red", "warn": "yellow"}.get(mood, "blue")
        dot = [(f" {S[mood] if mood in ('ok', 'bad') else S['on']} ", self.at(tone, bold=True))] if head else []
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
        border = self.at("mauve" if selected else "red" if bad else "line", bold=selected)
        left = dot + [(head + " ", self.at("red" if mood == "bad" else "text", bold=True))] if dot else []
        up = system.uptime()
        side = [(f" up {up} ", self.at("faint"))] if up and not isinstance(status, list) else []
        if selected:
            side = [(" Enter opens ", self.at("mauve", bold=True))]
        elif bars and mood == "bad" and not isinstance(status, list):
            side = [(" type fix, then Enter ", self.at("yellow"))]
        if not lines:
            row = self.edge(w, border, left, side)
            return [[(S["h"] * 2, border)] + row[1:-1] + [(S["h"] * 2, border)]]
        return self.box(w, left, lines[:max(1, most)], border, side)

    def suggestions(self):
        """Sentences to try, shown under the input box. App fills this in."""
        return []

    def frame(self, crumbs, body, lead="", status="health", selected=False, prompt="", buf="", keys=None,
              scroll=0, focus=None, color=None, right=None, hidden=False, accent="mauve", cards=False,
              buttons=None, hint=""):
        """Draw a whole screen. Returns (scroll, row where the body starts, body rows that fit).

        body: rows, or a function (width, height) that gives rows. cards: a screen with cards, where the
        input box comes right under them. buttons: [(key, text, colour)] instead of the input box."""
        self.scr.erase()
        H, W = self.scr.getmaxyx()
        self.hot = []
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
        if lead:
            rows.append([(shorten(lead, w), self.at("soft"))])
        rows += gap
        try_these = self.suggestions() if cards and not small else []
        foot = (5 if try_these else 4) + (1 if roomy else 0)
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
        y = H - foot
        if cards or buttons:
            y = min(y, top + len(body) + (1 if roomy and cards else 0))
        at = self.input_box(y, x, w, prompt, buf, color, buttons, hint)
        if try_these:
            pills = self.chips(try_these, w - 5, 1)
            if pills:
                self.draw_row(y + 3, [("Try  ", self.at("faint"))] + pills[0], x)
                col = x + 5
                for text, _ in pills[0]:
                    if text.strip():
                        self.hot.append((y + 3, col, col + len(text), text.strip(" []")))
                    col += len(text)
        self.draw_row(H - 1, self.caps(keys or self.keybar(), w), x)
        try:
            curses.curs_set(0 if hidden or buttons else 1)
            self.scr.move(*at)
        except curses.error:
            pass
        self.scr.refresh()
        self.status_at = (status_top, top - 1 - len(gap))
        return scroll, top, view

    def input_box(self, y, x, w, prompt, buf, color, buttons, hint):
        """The box to type in, or buttons for a yes-or-no question. Returns where the cursor goes."""
        if buttons:
            row = []
            for key, text, tone in buttons:
                row += [(f" {key} ", self.at("dark", tone, True)), (f" {text} ", self.at("text", "lift", True)), ("   ", 0)]
            self.draw_row(y + 1, row, x)
            return y + 1, x
        tone = color or "mauve"
        border = self.at(color or "line", bold=bool(color))
        fill = "panel"
        room = w - 7
        shown = buf if len(buf) <= room else S["dots"] + buf[-(room - len(S["dots"])):]
        line = [(">", self.at(tone, fill, True)), (" ", self.at("text", fill))]
        tip = LETTERS.get(buf) if not prompt else None
        if tip:
            line += [(shown, self.at("text", fill, True)), (f"   Enter: {tip}", self.at(tone, fill))]
        elif buf or not hint:
            line += [(shown, self.at("text", fill, True))]
        else:
            line += [(shorten(clean(hint), room), self.at("faint", fill))]
        left = [(f" {shorten(clean(prompt), w - 8)} ", self.at(tone, bold=True))] if prompt else []
        for n, r in enumerate(self.box(w, left, [line], border)):
            self.draw_row(y + n, r, x)
        return y + 1, x + 4 + len(shown)

    def keybar(self):
        """The keys of a screen with cards: [(key, what it does)]."""
        n = len(self.stack[-1].items) - 1 if self.stack else 0
        home = len(self.stack) < 2
        last = max([it.num or 0 for it in self.stack[-1].items]) if n > 1 else 0
        keys = [(f"1-{last}" if last > 1 else "Enter", "open")]
        keys += [("A", "actions")] if self.has_actions() else [("\u2191\u2193\u2190\u2192", "move")] if n > 1 else []
        keys += [("/", "search", "find"), ("U", "undo"), ("?", "help"), ("L", "Linux shell", "Linux")]
        return keys + ([] if home else [("Esc", "back")]) + [("Q", "exit")]

    def has_actions(self):
        return False

    # ---------- cards ----------
    def card_line(self, item):
        """([texts, longest first], colour) for the line under a card's name. None: use its description."""
        return None

    def strip(self, scr):
        """What the line under the cards says about the chosen one: (pills or None, text)."""
        return None, ""

    def build(self, scr, w, room):
        """The cards of a screen. Returns rows and {item number: where it is}."""
        top = []
        if scr.note:
            top += [[(ln, self.at("yellow"))] for ln in self.wrap(scr.note, w)]
        top += [[(clean(ln)[:w], self.at("red", bold=True) if ln.startswith(">") else self.at("soft"))] for ln in scr.show]
        items = list(enumerate(scr.items))[1:]
        if not items:
            return top + [[("Nothing here yet.", self.at("faint"))]], {}
        whole = any(it.kind not in ("area", "sub", "option", "more") for _, it in items)     # text that must be read
        areas = all(it.kind == "area" for _, it in items)
        if w >= 74:
            cols = 4 if areas else 2 if whole or len(items) < 3 else 3
        else:
            cols = 2 if w >= 48 and not whole else 1
        gap = 2 if w >= 100 or areas else 1
        cw = (w - gap * (cols - 1)) // cols
        widths = [cw + (n < (w - gap * (cols - 1)) % cols) for n in range(cols)]
        scr.cols = cols
        on = next((it for i, it in items if i == scr.sel), None)
        pills, text = self.strip(scr) if on or scr.sel == 0 else (None, "")
        legend = [(asc(f"{S['dag']} asks first   {S['ddag']} can't be undone: type the name to go ahead"), self.at("faint"))]
        under = [[(ln, self.at("soft"))] for ln in self.wrap(text, w)[:2]] if text else []
        under = (self.chips(pills, w, 2) if pills else []) + under
        if scr.legend and any(it.mark for _, it in items):
            under.append(legend)
        # As much text on the cards as fits on the screen, but at least one line.
        for most in ([99] if whole else [3, 2, 1]):
            rows, regions = self.lay_out(items, scr, widths, gap, most, len(top), 1 < most < 99)
            if len(top) + len(rows) + len(under) + (most > 1) <= room:
                under = [[]] * (most > 1) + under
                break
        spare = room - len(top) - len(rows)
        return top + rows + (under[:spare] if spare > 0 else []), regions

    def lay_out(self, items, scr, widths, gap, most, start, airy=False):
        rows, regions, cols = [], {}, len(widths)
        for k in range(0, len(items), cols):
            if airy and k and cols > 1:
                rows.append([])
            group = items[k:k + cols]
            drawn = [self.card(it, cw, scr.sel == i, ACCENTS[it.num - 1] if it.kind == "area" else scr.accent, most)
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
        quiet = it.stub
        border = self.at(accent if on else "line", bold=on)
        left = [(f" {it.num} ", self.at("dark", "faint" if quiet else accent, True))] if it.num is not None else []
        room = cw - 3                                       # the space on the right may be used too
        name = self.at(accent if on else "faint" if quiet else "white", fill, True)
        lines = [[(ln, name)] for ln in self.wrap(it.title, room)]
        state = self.card_line(it)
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
        elif it.body:
            body = self.wrap(it.body, room)
            if len(body) > most:
                body = body[:most - 1] + [shorten(" ".join(body[most - 1:]), room)]
            lines += [[(ln, self.at("faint" if quiet else "soft", fill))] for ln in body]
        mark = it.mark.strip()
        right = [(" soon ", self.at("faint"))] if quiet else \
            [(f" {mark} ", self.at("red" if mark == S["ddag"] else "yellow", bold=True))] if mark else []
        return left, lines, border, right

    def draw(self, prompt=None, buf=None, color=None, keys=None):
        scr = self.stack[-1]
        if self.backdrop:                    # a folder is open: keep it on the screen
            crumbs, rows, status, side = self.backdrop
            self.frame(crumbs, rows, "", status, prompt=prompt or "", buf=buf or "", keys=keys, color=color, right=side)
            return
        found = {}

        def body(w, room):
            rows, regions = self.build(scr, w, room)
            found.update(regions)
            focus = regions.get(scr.sel)
            if focus and scr.sel <= scr.cols:
                focus = (0, focus[1])        # at the first cards, also show the note above them
            return rows, focus[:2] if focus else None
        hint = f'Ask in plain English, or type any Linux command{S["dots"]}'
        if scr.example:
            hint += f' try "{scr.example}"'
        scr.scroll, top, view = self.frame(
            scr.crumbs, body, scr.lead, scr.status, scr.sel == 0, prompt, self.buf if buf is None else buf, keys,
            scr.scroll, None, color, accent=scr.accent, cards=True, hint="" if prompt else hint)
        if not found:
            return
        self.regions = {0: self.status_at + (0, 999)}
        for k, (r0, r1, x0, x1) in found.items():
            if r1 >= scr.scroll and r0 < scr.scroll + view:
                self.regions[k] = (top + r0 - scr.scroll, top + r1 - scr.scroll, x0, x1)

    # ---------- messages ----------
    def say(self, text, bad=False):
        """A short message, shown inside the status box."""
        self.msg, self.msg_bad, self.details = text, bad, None
        if self.stack:
            self.draw()

    def fail(self, title, text="", command=None):
        """Something went wrong. The reason shows in the status box; "details" shows all of it."""
        if self.refused:                 # it was never tried, so the reason says it all
            self.say(self.refused, bad=True)
            return
        lines = [ln.strip() for ln in clean_lines(text) if ln.strip()]
        short = title
        if lines:
            telling = [ln for ln in lines if any(w in ln.lower() for w in
                       ("error", "fail", "emerg", "denied", "cannot", "can't", "unable", "invalid", "not "))]
            short = f"{title}: {(telling or lines)[0]}"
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
        return (self.stack[-1].crumbs if self.stack else ["j++"]) + [title]

    def page(self, title, text, command=None, status="health"):
        """Text to read. Typing works here too: Enter sends it to the main screen."""
        top, buf = 0, ""
        while True:
            W = self.scr.getmaxyx()[1]
            lines = []
            for raw in clean_lines(text):
                lines += [raw] if len(raw) <= W - 3 else \
                    textwrap.wrap(raw, W - 3, subsequent_indent="  ", replace_whitespace=False,
                                  drop_whitespace=False) or [""]
            keys = [("\u2191\u2193", "scroll"), ("PgUp PgDn", "page"), ("Enter", "back"), ("?", "help"),
                    ("Esc", f"back {S['dot']} {len(lines)} lines")]
            top, _, view = self.frame(self._crumbs(title), [self.text_row(ln) for ln in lines],
                                      f"$ {command}" if command else "", status, buf=buf, keys=keys, scroll=top)
            k = self.getkey()
            if k is None or k == "resize":
                continue
            if k == "enter":
                if buf.strip():
                    self.pending = buf
                break
            if k in ("esc", "^c") or (k == "left" and not buf):
                if not buf:
                    break
                buf = ""
            elif k == "down":
                top += 1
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
            elif k in ("backspace", "left"):
                buf = buf[:-1]
            elif k == "mouse":
                what = self.getclick()[2]
                top = max(0, top - 3) if what == "up" else top + 3 if what == "down" else top
            elif len(k) == 1 and k.isprintable():
                buf += k

    def text_row(self, line):
        """A line of a page, with a little colour where it helps reading."""
        if line.startswith("## "):
            return [(line[3:], self.at("mauve", bold=True))]
        if line.startswith("$ "):
            return [(line, self.at("teal"))]
        m = re.match(r"([A-Z][A-Za-z' ,-]{2,24}[:?])(\s.*)", line)      # "Numbers: press 1 to 9..." in the help
        if m:
            return [(m.group(1), self.at("blue", bold=True)), (m.group(2), 0)]
        if re.search(r"\b(error|failed|failure|emerg|crit|denied|fatal)\b", line, re.I):
            return [(line, self.at("red"))]
        if re.search(r"\bwarn(ing)?\b", line, re.I):
            return [(line, self.at("yellow"))]
        return [(line, 0)]

    # Words in a list that say how something is doing, when they stand in a column of their own.
    STATES = {"active": "green", "running": "green", "on": "green", "enabled": "green", "failed": "red",
              "exited": "faint", "inactive": "faint", "dead": "faint", "off": "faint", "disabled": "faint",
              "stopped": "red"}

    def pick_rows(self, shown, items, sel, tint=None):
        """A numbered list as rows, with the chosen line marked. tint(i) gives the colour of an item's name."""
        w = self.scr.getmaxyx()[1] - 2
        rows = []
        for j, i in enumerate(shown):
            on = j == sel
            fill = "lift" if on else "base"
            text = clean(items[i])
            text = (text if len(text) <= w - 6 else text[:w - 6 - len(S["dots"])] + S["dots"]).ljust(w - 6)
            attr = self.at((tint and tint(i)) or "text", fill, on)
            row = [((S["sel"] if on else " ")[:1], self.at("mauve", fill, True)), (f"{i + 1:>3}  ", self.at("faint", fill))]
            m = re.search(r"(?<=\s\s)(\w+)(?=\s\s)", text)
            if m and m.group(1) in self.STATES:
                row += [(text[:m.start()], attr), (m.group(1), self.at(self.STATES[m.group(1)], fill)),
                        (text[m.end():], self.at("soft", fill))]
            else:
                row.append((text, attr))
            rows.append(row)
        return rows or [[("Nothing matches. Backspace to change what you typed.", self.at("faint"))]]

    def choose(self, title, items, hint="", status="health"):
        """Numbered list. Type a number or part of a name. Returns an index or None."""
        buf, sel, scroll = "", 0, 0
        while True:
            words = buf.lower().strip()
            shown = [i for i, t in enumerate(items) if words in t.lower()] if words and not words.isdigit() \
                else list(range(len(items)))
            sel = max(0, min(sel, len(shown) - 1))
            scroll, top, view = self.frame(
                self._crumbs(title), self.pick_rows(shown, items, sel), "", status, buf=buf,
                hint=hint or "Type a number or part of a name, then Enter", scroll=scroll, focus=(sel, sel),
                keys=[("\u2191\u2193", "move"), ("Enter", "pick"), ("PgUp PgDn", "page"), ("?", "help"), ("Esc", "back")])
            k = self.getkey()
            if k is None or k == "resize":
                continue
            if k in ("esc", "^c") or (k == "left" and not buf):
                return None
            if k == "enter":
                if words.isdigit():
                    if 0 < int(words) <= len(items):
                        return int(words) - 1
                    buf = ""
                elif shown:
                    return shown[sel]
                elif words in WORDS or buf in LETTERS:
                    self.pending = buf if words != "back" else None
                    return None
            elif k == "down":
                sel += 1
            elif k == "up":
                sel = max(0, sel - 1)
            elif k == "pgdn":
                sel += view
            elif k == "pgup":
                sel = max(0, sel - view)
            elif k == "home":
                sel = 0
            elif k == "end":
                sel = len(shown)
            elif k in ("backspace", "left"):
                buf = buf[:-1]
            elif k == "mouse":
                y, _, what = self.getclick()
                j = y - top + scroll
                if what == "up":
                    sel = max(0, sel - 3)
                elif what == "down":
                    sel += 3
                elif what and 0 <= j < len(shown) and top <= y < top + view:
                    sel = j
                    if what == "double":
                        return shown[j]
            elif len(k) == 1 and k.isprintable():
                buf += k
                if buf.isdigit() and len(items) < 10 and len(buf) == 1 and 1 <= int(buf) <= len(items):
                    return int(buf) - 1

    def ask(self, question, default=""):
        buf = ""
        while True:
            self.draw(prompt=question + (f" (Enter for {default})" if default else ""), buf=buf, color="yellow",
                      keys=[("Enter", "go ahead"), ("Esc", "stop")])
            k = self.getkey()
            if k is None or k == "resize":
                continue
            if k in ("esc", "^c"):
                self.draw()
                return None
            if k == "enter":
                self.draw()
                return buf.strip() or default or None
            if k == "backspace":
                buf = buf[:-1]
            elif len(k) == 1 and k.isprintable():
                buf += k

    def confirm(self, title, lines, level, name=None):
        """level 1: one key. level 2: red box, type the name (or 'yes')."""
        name = name or "yes"
        buf, scroll = "", 0
        red = level >= 2
        tone = "red" if red else "yellow"
        mark = f"{S['ddag']} Can't be undone: " if red else ""
        while True:
            w = self.scr.getmaxyx()[1] - 2
            body = []
            for text in lines:
                for ln in self.wrap_code(text, w - 4):
                    kind = "green" if ln.startswith("+") else "red" if ln.startswith("-") else \
                        "teal" if ln.startswith(("    ", "This runs: ")) else "text"
                    body.append([(ln, self.at(kind, "panel"))])
            head = shorten(clean(mark + title), w - 8)
            rows = self.box(w, [(f" {head} ", self.at(tone, bold=True))], body or [""], self.at(tone, bold=True))
            scroll, _, view = self.frame(
                self._crumbs("Are you sure?"), rows, buf=buf, scroll=scroll, color=tone, accent=tone,
                prompt=f"Type {name} and Enter to go ahead" if red else "",
                buttons=None if red else [("Y", "Go ahead", "green"), ("N", "Stop", "red")],
                keys=[("Enter", "go ahead"), ("\u2191\u2193", "scroll"), ("Esc", "stop")])
            k = self.getkey()
            if k is None or k == "resize":
                continue
            if k in ("down", "pgdn"):
                scroll += 1 if k == "down" else view
            elif k in ("up", "pgup"):
                scroll = max(0, scroll - (1 if k == "up" else view))
            elif k in ("esc", "left", "^c") or (not red and k in ("n", "N")):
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
            elif k == "backspace":
                buf = buf[:-1]
            elif len(k) == 1 and k.isprintable():
                buf += k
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
        """Arrow keys on the cards go where they point."""
        scr = self.stack[-1]
        last, sel, cols = len(scr.items) - 1, scr.sel, scr.cols
        if key == "right":
            sel = min(last, sel + 1)
        elif key == "left":
            sel = max(0, sel - 1)
        elif key == "down":
            under = sel + cols
            sel = min(1, last) if sel == 0 else under if under <= last else \
                last if (sel - 1) // cols < (last - 1) // cols else sel
        elif key == "up":
            sel = sel - cols if sel > cols else 0
        scr.sel = sel


def clean_lines(text):
    return [clean(ln) for ln in (text or "").replace("\r\n", "\n").split("\n")] or [""]
