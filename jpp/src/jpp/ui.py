"""The look of j++: one frame that every screen uses.

From top to bottom: who and where you are, a status panel (messages and errors show inside
it), the screen's own content, the input box and the keys. Everything is made of
text, so it works in PuTTY. theme.py has the colours and characters.
"""
import base64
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
import unicodedata

from . import __version__, daytime, dots, loglines, system, theme
from .form import Back
from .theme import S, asc
from .things import Thing, about


# Signs that take the room of two letters: Chinese, Japanese and Korean ones, and emoji.
WIDE_ONES = re.compile("[\u1100-\u115f\u2e80-\ua4cf\ua960-\ua97f\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6\U0001f000-\U0001faff\U00020000-\U0003fffd]")


def cells(text):
    """How many places a text takes on the screen."""
    return len(text) if text.isascii() else len(text) + sum(unicodedata.east_asian_width(ch) in "WF" for ch in WIDE_ONES.findall(text))


def in_cells(row):
    """A row was made as if every letter took one place. For each one that takes two, the next empty place goes, so the columns and
    the line at the side stay where they are."""
    out, owed = [], 0
    for text, attr in row:
        done = ""
        for part in re.split(r"(  +)", text):
            if part.startswith("  ") and owed:
                gone = min(owed, len(part) - 1)
                part, owed = part[gone:], owed - gone
            else:
                owed += cells(part) - len(part)
            done += part
        out.append((done, attr))
    return out


def pointer(how):
    """Show the pointer (1) or hide it (0). Terminals like vt100 can't hide it, and that is fine too."""
    try:
        curses.curs_set(how)
    except curses.error:
        pass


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
LETTERS = {"L": "Linux shell", "A": "actions", "F": "favorites", "S": "settings", "U": "undo", "Q": "exit j++", "/": "search",
           "?": "help for this screen"}

SETTINGS = ["j++", "Settings"]      # where the icon in the line at the top goes

KEYS = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
        curses.KEY_ENTER: "enter", curses.KEY_BACKSPACE: "backspace", curses.KEY_NPAGE: "pgdn",
        curses.KEY_PPAGE: "pgup", curses.KEY_HOME: "home", curses.KEY_END: "end", curses.KEY_F1: "f1",
        curses.KEY_MOUSE: "mouse", curses.KEY_RESIZE: "resize", curses.KEY_BTAB: "btab", curses.KEY_DC: "delete", curses.KEY_F3: "f3",
        curses.KEY_SLEFT: "s-left", curses.KEY_SRIGHT: "s-right", curses.KEY_SR: "s-up", curses.KEY_SF: "s-down", curses.KEY_SHOME: "s-home", curses.KEY_SEND: "s-end"}
NAMED = {"kHOM5": "^home", "kEND5": "^end", "kLFT5": "^left", "kRIT5": "^right", "kUP": "s-up", "kDN": "s-down"}       # keys that curses only knows by name
CHARS = {"\n": "enter", "\r": "enter", "\x7f": "backspace", "\b": "backspace", "\t": "tab"}
# What PuTTY and others send for keys that curses doesn't know under the name "xterm".
CODES = {"[A": "up", "[B": "down", "[C": "right", "[D": "left", "OA": "up", "OB": "down", "OC": "right", "OD": "left",
         "[H": "home", "[F": "end", "OH": "home", "OF": "end", "[1~": "home", "[7~": "home", "[4~": "end", "[8~": "end",
         "[5~": "pgup", "[6~": "pgdn", "[3~": "delete", "[Z": "btab", "[11~": "f1", "[[A": "f1", "OP": "f1",
         "OM": "enter", "Oj": "*", "Ok": "+", "Ol": "+", "Om": "-", "On": ".", "Oo": "/", "OX": "="}
CODES.update({"O" + chr(ord("p") + n): str(n) for n in range(10)})          # the number pad
CODES.update({"[1;5H": "^home", "[1;5F": "^end", "[1;5C": "^right", "[1;5D": "^left", "[13~": "f3", "OR": "f3", "[[C": "f3",
              **{f"[1;2{c}": f"s-{k}" for c, k in zip("ABCDHF", ("up", "down", "right", "left", "home", "end"))}})

# Keys at the bottom that can be clicked, and the key each one stands for.
CLICKS = {"Esc": "esc", "Enter": "enter", "?": "?", "Q": "Q", "L": "L", "A": "A", "U": "U", "F": "F", "/": "/", "Tab": "tab",
          "PgUp PgDn": "pgdn", "^C": "^c", "^X": "^x", "^V": "^v", "^R": "^r", "^N": "^n", "^S": "^s", "^F": "^f", "Del": "delete"}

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
# Every press and every release, also those that nobody needs: after one that wasn't asked for, ncurses waits for the next
# key without an end, and the numbers on the screen stand still. No "clicked", or it makes one of a quick press and release.
BUTTONS = 0
for _n in range(1, 6):
    BUTTONS |= getattr(curses, f"BUTTON{_n}_PRESSED", 0) | getattr(curses, f"BUTTON{_n}_RELEASED", 0)
WIDE, HIGH = 30, 15      # a box of the home screen in a window of 124 x 42, the size that it is made for
FULL = 4 * WIDE + 3      # four of them, with one free column between two


def home_place(W, H):
    """Where the home screen stands in a window: (first column, how wide the boxes are together, free rows after the first line,
    after the second one, and above the keys)."""
    wide = min(W - 1, FULL)
    return max(1, (W - wide) // 2), wide, 1 if H >= 38 else 0, 1 if H >= 30 else 0, 1 if H >= 38 else 0


class Item:
    def __init__(self, num, title, body="", kind="", data=None, accent=None):
        self.num, self.title, self.body, self.kind, self.data = num, title, body, kind, data
        self.accent = accent
        self.look, self.group = "job", ""       # on a screen with small boxes: its picture, and the heading above it

    @property
    def key(self):
        """The key that opens it: the numbers of the keyboard from left to right, so 0 comes after 9."""
        return "" if self.num is None else "1234567890-="[self.num - 1] if self.num <= 12 else str(self.num)


class Rows(list):
    """The rows of a screen with cards, that knows which rows belong together."""

    def __init__(self, rows, regions, box=None):
        super().__init__(rows)
        self.box, self.parts = box, sorted({(r[0], r[1]) for r in regions.values()})

    def block(self, row, top):
        if self.box is not None:
            return self.box.block(row, top)
        return next((p for p in self.parts if p[0] <= row <= p[1]), None)


class Screen:
    """What to show: numbered cards. Item 0 is always the status panel."""

    def __init__(self, crumbs, lead, items, status="health", note="", accent=None):
        self.crumbs, self.lead = crumbs, lead
        self.items = [Item(None, "status", kind="status")] + items
        self.status, self.note = status, note
        self.accent = accent or "orange"
        self.tiles, self.box = False, None         # small boxes like in a folder, instead of cards
        self.show = []            # lines to show as they are, like a piece of a settings file
        self.sel = 1 if items else 0
        self.marked = True        # is the chosen card shown? On the home screen only once somebody moves to one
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
        self.backdrop = None         # (title, rows, status, top right, more for frame()) drawn instead of the screen
        self.form = None             # the questions of the job that runs now
        self.walk = None             # what it asks them with
        self.purpose = ""            # what somebody just said yes to
        self.went_back = False       # the last question was left with Esc, not with a no
        self.on_back = False         # this Esc was a click on Back
        self.hushed = False           # while j++ only looks for names (lookup.quietly), nothing is drawn
        self.patient = False         # may a timer say that it takes a moment? Only on a real screen
        self.acted_at = 0            # when a number did something at once
        self.regions, self.hot, self.spots, self.left, self.fits = {}, [], [], 1, 1
        self.aim = None              # the arrows are on the line at the top: which name of self.spots is chosen
        self.lines = []              # which line of a list each row on the screen is
        self.stack = []
        self.mouse = True
        self.clicked = (0, 0, None)
        self.spent = None            # when the click was that opened something
        self.opened_at = 0, 0           # when and where a double click opened something on the home screen
        self.last_click, self.waiting = (0, 0, 0), []       # waiting: clicks that came together with another one
        self.pointer = (0, 0)        # where the mouse was with the last click
        self.did = None              # what that click was: click, double or right
        self.ctrl_click = "right"    # Ctrl and a click: for a mouse with one button. In a folder it is "ctrl" and chooses several
        self.follows = False         # is the mouse followed while its button is down?
        self.raw = False             # do Ctrl+C, Ctrl+Z and Ctrl+S reach j++ as keys? In folders and texts they do
        self.painter = None          # draws the screen instead of j++: the text window
        self.tick = 1000             # how long to wait for a key before the screen is drawn again
        self.idle = False            # nobody pressed anything since the screen was drawn
        self.later = None            # a key that was read already
        self.ahead = []              # [(key, click, pasted)]: what was pressed while j++ waited for a command
        self.jobs = 0                # how many jobs are open, one in the other
        self.clock_at = None         # (column, text, colour) of the clock in the line at the top
        self.about = None            # what the whole page that is open is about, if it is about one thing
        self.pasted = self.text_clip = ""       # what the terminal pasted, and what was copied in a text window
        self.rubout = None           # is Backspace another key than Ctrl+H here?
        self.refill = None           # (title, answers) of the form that a list came from, when it is made again
        self.after = None            # what to show again when a list is made anew, after a job from its menu
        self.colours = theme.Colours()
        self.simple = False          # only the 8 standard colours

    # ---------- curses setup ----------
    def setup_curses(self):
        pointer(1)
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
                curses.mousemask(BUTTONS | curses.BUTTON_CTRL)
                curses.mouseinterval(0)          # j++ sees a double click itself, so one click shows at once
            else:
                curses.mousemask(0)
        except curses.error:
            pass

    def follow_mouse(self, on):
        """Tell about the mouse too while its button is held down, to mark a piece of text."""
        self.follows = on and self.mouse
        try:
            if self.follows:
                curses.mousemask(BUTTONS | curses.REPORT_MOUSE_POSITION | curses.BUTTON_CTRL | curses.BUTTON_SHIFT)
                curses.mouseinterval(0)
            else:
                curses.mousemask(0)
                self.set_mouse(self.mouse)
            self.scr.refresh()
            if self.mouse:
                os.write(sys.__stdout__.fileno(), b"\x1b[?1002h" if self.follows else b"\x1b[?1002l\x1b[?1000h")
        except (curses.error, OSError, ValueError, AttributeError):
            pass

    def raw_keys(self, on):
        """on: Ctrl+C, Ctrl+Z, Ctrl+S and the like are keys. Off: Ctrl+C stops what runs."""
        self.raw = on
        try:
            if on:
                curses.raw()
            else:
                curses.noraw()
                curses.cbreak()
        except curses.error:
            pass

    def soon(self, seconds=0.0):
        """When nothing new is on the screen after so many seconds, say that it goes on (still_busy). 0: never mind."""
        if self.patient:
            signal.setitimer(signal.ITIMER_REAL, seconds)

    def breathe(self):
        """Called again and again while j++ waits for a command. The clock goes on, and Esc, or a click on Back, gets out of a job that
        only looks. What is typed meanwhile counts when it is done."""
        if curses.isendwin() or not self.stack:
            return
        if self.clock_at and not self.painter:
            col, said, tone = self.clock_at
            now = daytime.text()
            if now != said and len(now) == len(said):
                self.put(0, col, now, tone)
                self.clock_at = col, now, tone
                self.scr.refresh()
        self.scr.timeout(0)
        try:
            while (k := self._key(False)) is not None:
                found = [(k, self.clicked, self.pasted)] + [("mouse", w, "") for w in self.waiting]
                self.waiting = []
                for key in found:
                    y, x, what = key[1]
                    out = key[0] == "esc" or key[0] == "mouse" and what == "click" and self.under(y, x) == ("key", "esc")
                    if key[0] == "^c":
                        raise KeyboardInterrupt
                    if out and system.CARRYING:
                        self.still_busy("This is being done right now. Ctrl+C stops it.")
                    elif out and self.jobs:
                        self.ahead = []
                        raise system.Left
                    elif key[0]:
                        self.ahead.append(key)
                self.scr.timeout(0)
        except SystemExit:                                  # the window is gone. What was begun is still finished
            if not system.CARRYING:
                raise
        finally:
            self.scr.timeout(self.tick)

    def still_busy(self, says="One moment\u2026", *_):
        """In the box where somebody types, so nobody thinks that Enter did nothing."""
        says = asc(says if isinstance(says, str) else "One moment\u2026")       # the timer calls it with its number
        try:
            if not curses.isendwin():
                H, W = self.scr.getmaxyx()
                room = min(W - 2 - self.left * 2, WIDEST) - 6
                if self.painter:
                    self.put(H - 2, self.left, says, self.at("soft"))
                    self.scr.refresh()
                    return
                self.put(H - 3, self.left + 4, shorten(says, room).ljust(room), self.at("soft", "panel"))
                self.scr.refresh()
        except curses.error:
            pass

    def getkey(self):
        """A key as text: "a", "up", "enter", "esc", "^c"... None when a second passed without one."""
        self.soon()
        k = self.next_key()
        self.idle = k is None
        if k:
            self.soon(0.4)
        return k

    def next_key(self):
        self.on_back = False
        if self.waiting:
            self.clicked = self.waiting.pop(0)
            return "mouse"
        if self.ahead and not self.later:
            self.later, self.clicked, self.pasted = self.ahead.pop(0)
        k, self.later = self.later or self._key(), None
        if k is None:
            return None
        at, self.acted_at = self.acted_at, 0
        if k == "enter" and time.monotonic() - at < 1.5:
            return ""                # the number before it did the job already, so this Enter isn't for the new screen
        return k

    def _key(self, wait=True):
        if wait and self.tick == 1000:
            self.scr.timeout(1010 - int(daytime.now() % 1 * 1000))       # with every second of the clock at the top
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
        if k in (curses.KEY_BACKSPACE, "\x7f"):
            self.rubout = True
        if isinstance(k, int):
            return KEYS.get(k) or NAMED.get(self.key_name(k), "")
        if k == "\b" and self.painter and self.has_rubout():
            return "^h"                                     # Ctrl+H: replace
        if k == "\x1b":
            return self._code()
        if k in CHARS:
            return CHARS[k]
        return "^" + chr(ord(k) + 96) if ord(k) < 32 else k

    def key_name(self, k):
        try:
            return curses.keyname(k).decode("ascii", "replace")
        except (curses.error, ValueError):
            return ""

    def has_rubout(self):
        if self.rubout is None:
            try:
                self.rubout = curses.erasechar() == b"\x7f"
            except curses.error:
                self.rubout = False
        return self.rubout

    def _next(self, special=False):
        try:
            k = self.scr.get_wch()
            return k if special or isinstance(k, str) else ""
        except (curses.error, KeyboardInterrupt):
            return ""

    def _code(self):
        """The rest of a key that starts with Esc. Unknown ones do nothing, so they never end up as text."""
        self.scr.timeout(40)
        try:
            code = self._next(True)
            if not code:
                return "esc"
            if code == "\x1b" or not isinstance(code, str):  # Esc, and a click or another key that came together with it
                k = self._code() if code == "\x1b" else self._events() if code == curses.KEY_MOUSE else KEYS.get(code, "")
                if k in ("mouse", "esc"):
                    self.ahead.append((k, self.clicked, self.pasted))
                    return "esc"
                return k                                    # Alt and an arrow is the arrow
            if code == "O":
                code += self._next()
            elif code == "[":
                while len(code) < 40:
                    ch = self._next()
                    code += ch
                    if not ch or ("@" <= ch <= "~" and code != "[["):
                        break
                if code == "[200~":                         # what the terminal pastes comes between two marks
                    text = ""
                    while not text.endswith("\x1b[201~"):
                        ch = self._next()
                        if not ch:
                            break
                        text += ch
                    self.pasted = text.removesuffix("\x1b[201~")
                    return "pasted"
                if code == "[M":                            # a mouse report in the old style
                    b, x, y = [ord(self._next() or " ") - 32 for _ in range(3)]
                    return self._mouse(b, x, y, b & 3 != 3)
                m = re.fullmatch(r"\[<(\d+);(\d+);(\d+)([Mm])", code)
                if m:
                    return self._mouse(*map(int, m.groups()[:3]), m.group(4) == "M")
            return CODES.get(code, "")
        finally:
            self.scr.timeout(self.tick)

    def _mouse(self, button, x, y, down):
        what = {64: "up", 65: "down"}.get(button) or ({0: "click", 2: "right", 16: self.ctrl_click}.get(button) if down else None)
        if self.follows and not what:
            what = "drag" if button & 32 else "release" if not down else None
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
            what = "up" if b & getattr(curses, "BUTTON4_PRESSED", 0) else "down" if b & getattr(curses, "BUTTON5_PRESSED", 0) else \
                "right" if b & curses.BUTTON3_PRESSED else self.ctrl_click if b & curses.BUTTON1_PRESSED and b & curses.BUTTON_CTRL else \
                "shift" if self.follows and b & curses.BUTTON1_PRESSED and b & curses.BUTTON_SHIFT else "click" if b & curses.BUTTON1_PRESSED else \
                "release" if self.follows and b & curses.BUTTON1_RELEASED else "drag" if self.follows and b & curses.REPORT_MOUSE_POSITION else None
            if what:
                found.insert(0, (y, x, what))
        self.waiting += [(y, x, self.twice(what, y, x)) for y, x, what in found]
        if not self.waiting:
            return ""
        self.clicked = self.waiting.pop(0)
        return "mouse"

    def twice(self, what, y, x):
        """Two clicks at the same place, shortly after each other, are a double click. A third one starts again."""
        if what in ("release", "drag"):
            return what
        now = time.monotonic()
        then, row, col = self.last_click
        if what == "click" and now - self.opened_at[0] < 0.6 and self.opened_at[1] == y:
            return None                             # a third or fourth one, after the double click that opened something on the home screen
        again = what == "click" and row == y and abs(col - x) < 2 and now - then < 0.6
        self.last_click = (now, y, x) if what == "click" and not again else (0, 0, 0)
        if again and self.spent == then:
            return None
        return "double" if again else what

    def one_click(self):
        """One click opens something. For somebody who clicks twice, the second one does nothing: not again the same, and nothing
        with what is under the pointer by then."""
        self.spent = self.last_click[0]
        self.waiting = [w for w in self.waiting if w[2] != "double"]

    def enough(self):
        """A double click on the home screen opened something. More clicks right after it don't count for what is there now."""
        self.opened_at = time.monotonic(), self.pointer[0]
        self.waiting = [w for w in self.waiting if w[2] not in ("click", "double")]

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
        cap, word = self.at("orange", bold=True), self.at("faint")
        keys = [(asc(k[0]), k[1], k[-1]) for k in keys]

        def size(gap=1):
            return sum(len(k) + len(t) + 1 + gap for k, t, _ in keys) - gap
        for n in reversed(range(len(keys))):
            if size() > width:
                keys[n] = (keys[n][0], keys[n][2], keys[n][2])
        for least in ("Q", asc("\u2191\u2193\u2190\u2192"), "U", "PgUp PgDn", "A", "/", "?"):
            if size() > width and keys[0][0] != least:       # Esc and L stay as long as possible
                keys = [k for k in keys if k[0] != least]
        while len(keys) > 1 and size() > width:
            keys.pop(-2)
        gap = " " * next((n for n in (4, 3, 2) if size(n) <= width), 1)
        row = []
        for k, t, _ in keys:
            row += [(k, cap), (f" {t}{gap}", word)]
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
        for text, attr in in_cells(row) if any(WIDE_ONES.search(text) for text, _ in row) else row:
            self.put(y, x, text, attr)
            x += cells(text)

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

    def alerts(self):
        """How many things are wrong. App knows."""
        return 0

    def corner(self, home=False):
        """The right side of the line at the top, the longest first: who is logged in where, the version, alerts, the time."""
        clock = [(daytime.text(), self.at("faint"))]
        many = self.alerts()
        gear = [(S["gear"], self.at("orange", bold=True)), ("  ", 0)]
        named = [(S["gear"] + " Settings", self.at("orange", bold=True)), ("   ", 0)]
        if home:
            gap, version = [("   ", 0)], [(f"j++ {__version__}", self.at("faint"))]
            wrong = [(S["on"] + " ", self.at("red")), (f"{many} alert{'s' * (many != 1)}", self.at("faint"))] + gap if many else []
            badge = [(f" {self.badge()} ", self.at("dark", "yellow", True))] + gap if self.badge() else []
            return [badge + named + version + gap + wrong + clock, badge + gear + version + gap + wrong + clock, badge + gear + wrong + clock, badge + gear + wrong[:-1], badge + gear[:-1]]
        wrong = [(S["on"] + " ", self.at("red", bold=True)), (f"{many} alert{'s' * (many != 1)}  ", self.at("red", bold=True))] if many else []
        version = [(f"j++ {__version__}  ", self.at("faint"))]
        who = [(f"{clean(getpass.getuser())}@{clean(socket.gethostname())}  ", self.at("faint"))]
        badge = [(f" {self.badge()} ", self.at("dark", "yellow", True)), ("  ", 0)] if self.badge() else []
        return [badge + who + named + version + wrong + clock, badge + named + version + wrong + clock, badge + gear + version + wrong + clock, badge + gear + wrong + clock, badge + gear + wrong, badge + gear[:-1]]

    def corner_spots(self, row, x):
        """The settings and the alerts in the line at the top open with a click, on every screen."""
        for text, _ in row:
            if text.startswith(S["gear"]) and text.strip() in (S["gear"], S["gear"] + " Settings"):
                self.hot.append((0, x, x + len(text), ("place", SETTINGS)))
            elif text.strip().endswith((" alert", " alerts")):
                self.hot.append((0, x - 2, x + len(text.rstrip()), ("open", "alerts")))
            x += len(text)

    def where(self):
        """The names of the screens that a list, a page or a question belongs to."""
        return self.stack[-1].crumbs if self.stack else ["j++"]

    def is_place(self, crumbs):
        """Is there a screen with this address? App knows."""
        return False

    def shown_server(self):
        """The name of the server that the home screen is about."""
        return socket.gethostname()

    def path(self, crumbs, w, right, accent):
        """Home > Upkeep > Services, and on the right the first of the rows that fits. A click on a name goes there: self.spots
        says where the names stand, as (from, to, crumbs). self.aim: the one that the arrows chose."""
        parts = [(clean(n), list(crumbs[:i + 1])) for i, n in enumerate(["Home"] + list(crumbs[1:]))]
        gap = f" {S['sep'] if len(crumbs) > 1 else '>'} "

        def wide(row):
            return sum(len(t) for t, _ in row)
        need = len(gap.join(n for n, _ in parts))
        side = next((r for r in right if need + wide(r) + 2 <= w), right[-1] if right else [])
        room = w - wide(side) - 2
        while len(parts) > 2 and len(gap.join(n for n, _ in parts)) > room:       # Home stays, the names after it make room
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
        last = shorten(names[-1], max(5, room - len(text)))
        row = [(text, self.at("faint")), (last, self.at(accent, bold=True))]
        if len(crumbs) == 1:                                  # Home > web-01: the server that the boxes are about
            server = shorten(clean(self.shown_server()), max(5, room - len(last) - len(gap)))
            row, text, last = [(last, self.at(accent, bold=True)), (gap, self.at("faint")), (server, self.at("faint"))], last + gap, server
        if self.aim is not None and self.spots:
            self.aim = min(self.aim, len(self.spots) - 1)
            a, b, whole = *self.spots[self.aim][:2], text + last
            row = [(whole[:a], self.at("faint")), (whole[a:b], self.at("text", "lift", True)), (whole[b:], self.at("faint"))]
        return row + [(" " * (w - len(text) - len(last) - wide(side)), 0), *side]

    def tool_row(self, tools, w, y, x):
        """Small buttons in one row, like Back and Delete in a folder. Fewer when there is no room, the last ones go first."""
        row, col = [], 0
        for text, key, on in tools:
            text = f" {clean(text)} "
            if col + len(text) > w:
                break
            row += [(text, self.at("dark", "orange", True) if on else self.at("text", "chip")), (" ", 0)]
            self.hot.append((y, x + col, x + col + len(text), ("key", key)))
            col += len(text) + 1
        return row

    def overview(self, w, selected):
        """The line under Home, or a message in its place. Up to three lines when the message is long. What is wrong is only
        counted, in the line above it."""
        text, tone = self.msg, "red" if self.msg_bad else "white"
        if not text:
            fill = "lift" if selected else "base"
            return [[("J++", self.at("white", fill, True)), ("  SERVER OVERVIEW", self.at("faint", fill))]]
        rows = self.wrap(text, w - 3)
        if len(rows) > 3 or self.details and self.msg:
            self.details = self.details or ("Message", text, None)
            rows = rows[:2] + [asc("Type details to read it all.")]
        fill = "lift" if selected else "base"
        return [[((S["on"] + " ") if not n and tone in ("red", "yellow") else "  " if tone in ("red", "yellow") else " ", self.at(tone, fill, True)), (ln, self.at(tone, fill, True))] for n, ln in enumerate(rows)]

    def status_base(self, status):
        """[(text, "ok" | "warn" | "bad" | "plain")] for the status panel. App fills this in."""
        return []

    def meters(self):
        """[(name, percent)] for the bars. App fills this in."""
        return []

    def bars(self, width):
        """Disk, memory and processor as thin bars of dots, in one row."""
        found = [(n, p) for n, p in self.meters() if p is not None]
        if not found:
            return None
        each = (width - 3 * (len(found) - 1)) // len(found)
        row = []
        for n, (name, percent) in enumerate(found):
            tone, text = "red" if percent > system.BUSY else "orange", f" {percent}%".rjust(5)
            size = max(4, each - len(name) - 1 - len(text))
            row += [("   ", self.at("text", "panel"))] if n else []
            row += [(name + " ", self.at("soft", "panel")), *dots.text_bar(size, percent, tone, lambda t: self.at(t, "panel")),
                    (text, self.at("red" if percent > system.BUSY else "text", "panel", percent > system.BUSY))]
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
            attr = self.at("red" if self.msg_bad else "white", "panel", True)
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
        border = self.at("orange" if selected else "red" if bad else "line", bold=selected)
        tone = {"ok": "green", "bad": "red", "warn": "yellow"}.get(mood, "faint")
        dot = [(f" {S[mood] if mood in ('ok', 'bad') else S['on']} ", self.at(tone, bold=True))] if head else []
        left = dot + [(head + " ", self.at("red" if mood == "bad" else "text", bold=True))] if dot else []
        for text, tint in short:                              # a small window has no room for the bars
            piece = [(f"{S['dot']} " if left else " ", self.at("faint")), (f"{text} ", self.at(tint, bold=tint == "red"))]
            if sum(len(t) for t, _ in left + piece) <= w - 4:
                left += piece
        up = system.uptime()
        side = [(f" up {up} ", self.at("faint"))] if up and not isinstance(status, list) and f"up {up}" not in head else []
        if bars and mood == "bad" and not isinstance(status, list):
            side = [(" type fix, then Enter ", self.at("yellow"))]
        if not lines:
            row = self.edge(w, border, left, side)
            return [[(S["h"] * 2, border)] + row[1:-1] + [(S["h"] * 2, border)]]
        return self.box(w, left, lines[:max(1, most)], border, side)

    def frame(self, crumbs, body, lead="", status="health", selected=False, prompt="", buf="", keys=None,
              scroll=0, focus=None, color=None, right=None, hidden=False, accent="orange", cards=False,
              buttons=None, hint="", cursor=None, tools=None):
        """Draw a whole screen. Returns (scroll, row where the body starts, body rows that fit).

        body: rows, or a function (width, height) that gives rows. Rows with a block(row, top) are boxes: a box is drawn
        whole or not at all. cards: a screen with cards. The input box is
        always right above the keys. buttons: [(key, text, colour)] instead of it, right under the question.
        cursor: a function that says where in the body somebody types, as (row, column). tools: [(text, key, on)] for a
        row of small buttons above the body; a click on one counts as its key."""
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
        small, roomy = H < 23, H >= 30
        gap = [[]] if roomy else []
        lead = clean(lead)
        home = cards and len(crumbs) == 1
        if home:                                             # the boxes say it all: only a message stands above them
            x, w, above, under, beneath = home_place(W, H)
            gap, foot = [[]] * under, 4 + beneath
            rows = [self.path(crumbs, w - 3, self.corner(True), accent)]
            says = self.overview(w, selected)
            status_top = max(1, 1 + above - len(says) // 3)
            rows += [[]] * (status_top - 1) + says + gap[:max(0, 3 - len(says)) if H >= 38 else 1]
            if len(rows[0]) > 2 and self.aim is None:           # Home > web-01: a click on the name shows the other servers
                at = len(rows[0][0][0]) + len(rows[0][1][0])
                self.hot.append((0, x + at, x + at + len(rows[0][2][0]), ("open", "servers")))
        else:
            rows = [self.path(crumbs, w, self.corner(), accent)]
            foot = 4 + (1 if roomy else 0)
        self.left = x
        self.corner_spots(rows[0], x)
        self.hot += [(0, x + a, x + b, ("place", to)) for a, b, to in self.spots]
        if not home:
            has = any(text.endswith(" Back") for text, _, _ in tools or ())       # a folder and the Live view have it in their row of buttons
            back = [] if has else self.tool_row([(f"{S['back']} Back", "esc", True)], w, 1, x) + [(" ", 0)]
            w1 = w - sum(len(t) for t, _ in back)
            lead = shorten(lead, w1)
            side = next((t for t in map(clean, right or self.title_right()) if len(lead) + len(t) + 2 <= w1), "")
            rows.append(back + [(lead, self.at("soft")), (" " * (w1 - len(lead) - len(side)), 0), (side, self.at("faint"))])
            rows += gap
            status_top = len(rows)
            rows += self.status_rows(status, w, selected, most=max(1, min(6, H - foot - len(rows) - 8)),
                                     bars=cards and not small) + gap
        if tools:
            rows.append(self.tool_row(tools, w, len(rows), x))
        top = len(rows)
        for y, row in enumerate(rows):
            self.draw_row(y, row, x)
        self.clock_at, col = None, x
        for text, tone in rows[0]:
            if re.fullmatch(r"\d\d:\d\d:\d\d", text):
                self.clock_at = col, text, tone
            col += len(text)
        view = max(1, H - foot - top)
        if callable(body):
            made = body(w, view)
            if home and x + w >= W and len(made[0]) > view:  # room for the bar that shows where you are
                made = body(w - 1, view)
            body, focus = made
        if focus:
            if focus[0] < scroll:
                scroll = focus[0]
            elif focus[1] >= scroll + view:
                scroll = focus[1] - view + 1
        self.fits = view
        scroll, shown = self.uncut(body, max(0, scroll), view, focus)
        for n in range(shown):
            if scroll + n < len(body):
                self.draw_row(top + n, body[scroll + n], x)
        if len(body) > view:                                 # where you are in a long list
            size = max(1, view * view // len(body))
            at = min(view - size, round(scroll * (view - size) / (len(body) - view)))
            for n in range(view):
                on = at <= n < at + size
                self.put(top + n, min(W - 1, x + w), S["full"] if on else S["v"], self.at("faint" if on else "line"))
        if home and not buttons:
            at = self.input_box(H - foot, x, w - 1, prompt, buf, color, buttons, hint, ">")
        else:
            at = self.input_box(min(H - foot, top + len(body)) if buttons else H - 4, x, w, prompt, buf, color, buttons, hint)
        if home and w == FULL:
            x += 1
        col, stands_for = x, None
        caps = self.caps(keys or self.keybar(), min(w, W - 1 - x))      # nothing can be written in the last corner
        for n, (text, _) in enumerate(caps):
            if n % 2 == 0:                                   # a key, and then what it does
                stands_for = CLICKS.get(text.strip())
            self.hot.append((H - 1, col, col + len(text), ("key", stands_for)))
            col += len(text)
        self.draw_row(H - 1, caps, x)
        typing = cursor and cursor()
        thin = theme.fine_dots() and not (typing or buttons or hidden or self.aim is not None or self.back or hint and not buf)
        if thin:                                             # a thin line instead of the block of the terminal
            self.put(*at, "\u258f", self.at("white"))
        if typing:
            at = (top + typing[0] - scroll, x + typing[1])
        try:
            seen = 0 if thin or hidden or self.aim is not None or buttons and not typing else 1
            pointer(0 if self.idle else seen)       # while numbers move by themselves, the pointer doesn't run along
            self.scr.move(*at)
            if self.idle and seen:
                self.scr.refresh()
                pointer(1)
        except curses.error:
            pass
        self.scr.refresh()
        self.status_at = (status_top, top - 1 - len(gap))
        return scroll, top, shown

    def uncut(self, body, scroll, view, focus):
        """Where to start, and how many rows to show, so no box is cut in two at the top or at the bottom."""
        block, rest = getattr(body, "block", None), max(0, len(body) - view)
        if not block or not rest:
            return min(scroll, rest), view
        cut = block(rest, True)
        scroll = min(scroll, cut[1] + 1 if cut and cut[0] < rest and cut[1] - cut[0] < view else rest)       # the last page may have a gap at its end
        cut = block(scroll, True) if scroll else None
        if cut and cut[0] < scroll and cut[1] - cut[0] < view:
            last = focus[1] if focus else len(body) - 1
            scroll = cut[0] if last < cut[0] + view else cut[1] + 1
        end = scroll + view
        while end < len(body):
            cut = block(end - 1, False)
            if not cut or cut[1] < end or cut[0] <= scroll:
                break
            end = cut[0]
        return scroll, end - scroll

    def pressed(self):
        """What a mouse click means: (row, column, what). A click on a key at the bottom or on a button
        is given back as that key, in what: ("key", key). A click on a name in the line at the top: ("place", crumbs)."""
        y, x, what = self.getclick()
        self.pointer = (y, x)
        self.did = what
        self.on_back = False
        does = self.under(y, x) if what in ("click", "double", "right") else None
        if does and (what != "right" or does[0] in ("server", "pin", "vm")) and (does[0] != "place" or what == "click"):       # the second click of a double click goes nowhere else
            self.on_back = does == ("key", "esc") and y < self.scr.getmaxyx()[0] - 1
            return y, x, does
        return y, x, what

    def leaves(self, typed):
        """Does this Esc leave the screen? With something typed, the first one only empties the box, but a click on Back means back."""
        return not typed or self.on_back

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
        elif len(k) == 1 and (k.isprintable() or ord(k) > 0xFFFF):       # also signs that are newer than this Python
            buf = buf[:at] + k + buf[at:]
        return buf

    def in_view(self, typed, room):
        """(the part of a typed text that fits, where the pointer stands in it)."""
        self.back = min(self.back, len(typed))
        at, dots = len(typed) - self.back, S["dots"]
        if cells(typed) > room:
            room = max(4, room - max(cells(typed[n:n + room]) - len(typed[n:n + room]) for n in range(0, len(typed), max(1, room // 2))))
        if len(typed) <= room:
            return typed, at
        start = min(len(typed) - room, max(0, at - room // 2))
        shown = typed[start:start + room]
        shown = dots + shown[len(dots):] if start else shown
        return shown[:-len(dots)] + dots if start + room < len(typed) else shown, at - start

    def input_box(self, y, x, w, prompt, buf, color, buttons, hint, icon=""):
        """The box to type in, or buttons for a yes-or-no question. Returns where the cursor goes."""
        if buttons:
            row = []
            for key, text, tone in buttons:
                start = x + sum(len(t) for t, _ in row)
                row += [(f" {key} ", self.at("dark", tone, True)), (f" {text} ", self.at("text", "lift", True)), ("   ", 0)]
                self.hot.append((y + 1, start, start + len(key) + len(text) + 4, ("key", key.lower())))
            self.draw_row(y + 1, row, x)
            return y + 1, x
        tone = color or "orange"
        border = self.at(color or "line", bold=bool(color))
        fill = "panel"
        room = w - 6
        icon = icon or S["find"]                             # a click on it searches, like Enter
        room -= len(icon)
        shown, at = self.in_view(buf, room)
        line = [(icon, self.at(tone, fill, True)), (" ", self.at("text", fill))]
        self.hot.append((y + 1, x + 1, x + 3 + len(icon), ("key", "enter")))
        if buf or not hint:
            line += [(shown, self.at("text", fill, True))]
        else:
            line += [(shorten(clean(hint), room), self.at("faint", fill))]
        left = [(f" {shorten(clean(prompt), w - 8)} ", self.at(tone, bold=True))] if prompt else []
        for n, r in enumerate(self.box(w, left, [line], border)):
            self.draw_row(y + n, r, x)
        return y + 1, x + 3 + len(icon) + cells(shown[:at])

    def keybar(self):
        """The keys of a screen with cards: [(key, what it does)]."""
        n = len(self.stack[-1].items) - 1 if self.stack else 0
        home = len(self.stack) < 2
        last = max(self.stack[-1].items, key=lambda it: it.num or 0).key if n > 1 else ""
        keys = [("A", "actions"), ("L", "linux"), ("/", "search", "find"), ("1" + ("…" if last in "0-=" else "-") + last if last not in ("", "1") else "Enter", "open box" if home else "open", "open")]
        keys += [("F", "favorites")] if home else []
        return keys + ([] if home else [("U", "undo")]) + [("?", "help")] + ([] if home else [("Esc", "back")]) + [("Q", "quit")]

    # ---------- cards ----------
    def card_line(self, item):
        """([texts, longest first], colour) for the line under a card's name. None: use its description."""
        return None

    def content(self, scr, w, room):
        """What stands on a screen: rows, {item number: where it is} and what else a click finds. App draws the home screen."""
        return (*self.build(scr, w, room), [])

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
        # As much text on the cards as fits on the screen, but at least one line.
        ways = [(99, False)] if whole else [(3, True), (3, False), (2, True), (2, False), (1, False)]
        pictures = len(scr.crumbs) == 2 and any(it.title in dots.PICTURE for _, it in items) and min(widths) - 4 >= dots.size()[0] + 14      # only on the first screen of a box
        for most, airy, art in [(*way, True) for way in ways if pictures] + [(*way, False) for way in ways]:
            rows, regions = self.lay_out(items, scr, widths, gap, most, len(top), airy, art=art)
            if len(top) + len(rows) <= room:
                break
        else:                        # a line or two too long: the last cards show only their name
            for few in range(1, 1 if whole else (len(items) + cols - 1) // cols):
                small, places = self.lay_out(items, scr, widths, gap, most, len(top), airy, few)
                if len(top) + len(small) <= room:
                    rows, regions = small, places
                    break
        return top + rows, regions

    def lay_out(self, items, scr, widths, gap, most, start, airy=False, few=0, art=False):
        """few: so many rows at the end have cards with only a name. art: with a picture made of dots on each card."""
        rows, regions, cols = [], {}, len(widths)
        for k in range(0, len(items), cols):
            if airy and k and cols > 1:
                rows.append([])
            group = items[k:k + cols]
            words = 0 if few and k // cols >= (len(items) - 1) // cols + 1 - few else most
            drawn = [self.card(it, cw, scr.sel == i, it.accent or scr.accent, words, art)
                     for cw, (i, it) in zip(widths, group)]
            tallest = max(len(lines) for _, lines, _ in drawn)
            boxes, x0 = [], 0
            for cw, (i, it), (left, lines, border) in zip(widths, group, drawn):
                boxes.append(self.box(cw, left, lines + [""] * (tallest - len(lines)), border))
                regions[i] = (start + len(rows), start + len(rows) + tallest + 1, x0, x0 + cw)
                x0 += cw + gap
            for line in range(tallest + 2):
                row = []
                for n, b in enumerate(boxes):
                    row += ([(" " * gap, 0)] if n else []) + b[line]
                rows.append(row)
        return rows, regions

    def card(self, it, cw, on, accent, most, art=False):
        """The pieces of one card: (left of the edge, lines, border colour)."""
        if art:
            fill, (wide, high) = "panel", dots.size()
            picture = dots.picture(it.title, lambda tone: self.at(tone or "text", fill)) or [[] for _ in range(high)]
            called = len(self.wrap(it.title, cw - wide - 5))
            left, words, border = self.card(it, cw - wide - 2, on, accent, max(most, high - 1) if most > 2 else max(0, high - called))
            words = [[]] * max(0, (high - len(words)) // 2) + words              # the words stand in the middle next to it
            lines = []
            for n in range(max(high, len(words))):
                row = list(picture[n]) if n < high else []
                row.append((" " * (wide + 2 - sum(len(t) for t, _ in row)), self.at("text", fill)))
                lines.append(row + (words[n] if n < len(words) else []))
            return left, lines, border
        fill = "panel"
        border = self.at(accent if on else "line", bold=on)
        left = [(f" {it.key} ", self.at(accent if on else "faint", bold=on))] if it.num is not None else []
        room = cw - 3                                       # the space on the right may be used too
        name = self.at(accent if on else "white", fill, True)
        lines = [[(ln, name)] for ln in self.wrap(it.title, room)]
        state = self.card_line(it) if most else None
        if state:
            texts, tone = state
            whole = [t for t in map(clean, texts) if len(t) + 2 <= room - 1] or \
                [t for t in map(clean, texts) if len(t) + 2 <= room]
            if whole and tone:
                lines.append([(S["on"] + " ", self.at(tone, fill)), (whole[0], self.at("soft", fill))])
            elif not tone:                                   # only a value, neither good nor bad
                lines.append([(whole[0] if whole else shorten(clean(texts[-1]), room), self.at("text", fill))])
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
        return left, lines, border

    def draw(self, prompt=None, buf=None, color=None, keys=None, hint=""):
        if self.hushed:
            return
        scr = self.stack[-1]
        if self.painter and prompt is None:
            self.painter()
            return
        if self.backdrop:                    # a folder is open: keep it on the screen
            crumbs, rows, status, side, more = self.backdrop
            self.frame(crumbs, rows, status=status, prompt=prompt or "", buf=buf or "", color=color, right=side, hint=hint, **{"lead": "", **more, **({"keys": keys} if keys else {})})
            return
        found, spots = {}, []

        def body(w, room):
            rows, regions, clicks = self.content(scr, w, room)
            spots.extend(clicks)
            found.update(regions)
            focus = regions.get(scr.sel)
            if focus and scr.sel <= scr.cols:
                focus = (0, focus[1])        # at the first cards, also show the note above them
            return Rows(rows, regions, getattr(scr, "box", None) if scr.tiles else None), focus[:2] if focus else None
        scr.scroll, top, view = self.frame(
            self.where() if prompt else scr.crumbs, body, scr.lead, scr.status, scr.sel == 0, prompt, self.buf if buf is None else buf, keys,
            scr.scroll, None, color, accent=scr.accent, cards=True, hint=hint)
        if not found:
            return
        self.regions = {0: self.status_at + (0, 999)}
        for k, (r0, r1, x0, x1) in found.items():
            if r1 >= scr.scroll and r0 < scr.scroll + max(1, view):
                self.regions[k] = (top + r0 - scr.scroll, top + r1 - scr.scroll, x0, x1)
        self.hot += [(top + r - scr.scroll, self.left + a, self.left + b, does) for r, a, b, does in spots if scr.scroll <= r < scr.scroll + view]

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
        if what == ("open", "alerts"):                       # what is open closes, like for a word that was typed
            self.pending, self.msg, self.details = "alerts", "", None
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

    def on_screen(self, page=True, title=""):
        """Something that was asked for is on the screen now. page=False: a list to choose from."""

    def keep_out(self, secret):
        """A password that was typed or made: it never stands in a command that j++ shows."""

    def inner(self, name, target):
        """A job that another job calls for one thing, like "Files it has open" in the menu of a program."""

    def answered(self, text):
        """Something was typed for a job that asks one thing after the other."""

    def opened(self, what, line):
        """A folder or a file is open now. line: the Linux command that does the same."""

    def page(self, title, text, command=None, status="health", things=None):
        """Text to read. Typing works here too: Enter sends it to the main screen.

        things: what the lines are about, for the right mouse button (things.about). Those lines can be
        chosen with a click. One Thing: the whole page is about that."""
        self.on_screen(title=title)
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
            lines, whose = [], []                # a line is a text, or a row with colours
            for n, raw in enumerate(raws):
                lines += self.log_rows(raw, W - 3) or ([raw] if len(raw) <= W - 3 else
                                                       textwrap.wrap(raw, W - 3, subsequent_indent="  ", replace_whitespace=False,
                                                                     drop_whitespace=False) or [""])
                whose += [n] * (len(lines) - len(whose))
            keys = [("\u2191\u2193", "scroll"), ("PgUp PgDn", "page"), ("?", "help"),
                    ("Esc", f"back {S['dot']} {len(lines)} line" + ("s" if len(lines) != 1 else ""))]
            if sel is not None:
                keys = [("Enter", "open")] + keys[1:]
            top, first, view = self.frame(self._crumbs(title), [(ln if isinstance(ln, list) else self.text_row(ln)) if whose[j] != sel else self.chosen_row(ln, W - 2)
                                                                for j, ln in enumerate(lines)],
                                          f"$ {command}" if command else "", status, buf=buf, keys=keys, scroll=top)
            if wants:
                on, how, wants = sel if wants != "empty" else None, wants, ""
                self.about = whole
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
                if self.leaves(buf):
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

    def log_rows(self, line, width):
        """A line of a log: the time, the program and the text stand apart, errors are red and warnings yellow. A long one goes on
        below its text. None: it isn't a line of a log."""
        if not line[:1] in "[0123456789JFMASONDTW" or not line or line[0] == "[" and not line[1:2].isdigit() and line[1:2] != " " and not line[1:4].isalpha():
            return None
        found = loglines.read(line, False)
        if not found.starts:
            return None
        from .doctor import harmless
        quiet = harmless(line)
        tones = {"name": "orange", "time": "faint", "strong": "white", "bad": "red", "warn": "yellow", "good": "green", "faint": "faint"}
        usual = "faint" if quiet else {"bad": "white", "warn": "white"}.get(found.level, "text")
        indent, rows = min(found.message, width // 3), []
        for n, (a, b) in enumerate(loglines.fold(line, width, indent)):
            row, at = [(" " * indent, self.at("text"))] if n else [], a
            for start, end, tone, bold in found.spans:
                start, end = max(start, at), min(end, b)
                if start < end:
                    row += [(line[at:start], self.at(usual)), (line[start:end], self.at("faint" if quiet else tones[tone], bold=bold))]
                    at = end
            rows.append([part for part in row + [(line[at:b], self.at(usual))] if part[0]])
        return rows

    def browse(self, window):
        """Show a window with boxes, like a folder. Gives back what was chosen."""
        self.on_screen(page=False)
        return window.run()

    def read(self, window, tell=""):
        """Show a text in its own window, to read or to write in."""
        self.on_screen(page=False)
        return window.run(tell)

    def chosen_row(self, line, width):
        line = "".join(t for t, _ in line) if isinstance(line, list) else line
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
        self.set_mouse(False)
        try:
            self.scr.erase()
            H, W = self.scr.getmaxyx()
            self.put(0, 0, shorten("To copy it: drag over the text below with the left mouse button.", W - 1), self.at("orange", bold=True))
            self.put(1, 0, shorten("PuTTY copies it when you let go. In other windows: Ctrl+Shift+C.", W - 1), self.at("soft"))
            lines = [text[n:n + W - 1] for n in range(0, len(text), W - 1)][:max(1, H - 6)] or [""]     # without a frame, so nothing else gets copied
            for n, ln in enumerate(lines):
                self.put(3 + n, 0, clean(ln))
            self.put(min(H - 1, 4 + len(lines)), 0, shorten("Any key goes back.", W - 1), self.at("faint"))
            self.scr.refresh()
            self.hand_out(text)
            while True:
                k = self.getkey()
                if k and k not in ("resize", "mouse"):
                    return
        finally:
            self.set_mouse(self.mouse)

    def hand_out(self, text):
        """Give a text to the clipboard of the person's own computer. Not every terminal takes it."""
        if not os.environ.get("TERM", "").startswith("linux") and len(text) < 50000:
            try:
                os.write(sys.__stdout__.fileno(), b"\x1b]52;c;" + base64.b64encode(text.encode("utf-8", "replace")) + b"\x07")
            except (OSError, ValueError):
                pass

    def popup(self, y, x, title, lines, start=0):
        """A small menu at the mouse, over what is on the screen. lines: [(text, mark)]. Returns a number or None."""
        H, W = self.scr.getmaxyx()
        wide = min(W - 4, max([len(clean(t)) + 2 * bool(m) for t, m in lines] + [len(clean(title)) + 2]) + 4)
        view = min(len(lines), H - 3)
        top, left = max(0, min(y, H - view - 3)), max(1, min(x + 1, W - wide - 2))
        sel, first = start, 0
        border = self.at("orange", "panel", True)
        while True:
            first = max(min(first, sel), sel - view + 1)
            rows = [[(S["tl"] + S["h"], border), (f" {shorten(clean(title), wide - 6)} ", self.at("text", "panel", True))]]
            rows[0].append((S["h"] * (wide - 1 - sum(len(t) for t, _ in rows[0])) + S["tr"], border))
            for n in range(first, first + view):
                text, mark = clean(lines[n][0]), lines[n][1].strip()
                on = n == sel
                fill = "lift" if on else "panel"
                text = shorten(text, wide - 4 - 2 * bool(mark))
                rows.append([(S["v"], border), ((S["sel"] if on else " ")[:1], self.at("orange", fill, True)),
                             (text, self.at("soft" if n == len(lines) - 1 and not on else "text", fill, on)),
                             (f" {mark}" if mark else "", self.at("yellow", fill, True)),
                             (" " * (wide - 3 - len(text) - 2 * bool(mark)), self.at("text", fill)), (S["v"], border)])
            rows.append([(S["bl"] + S["h"] * (wide - 2) + S["br"], border)])
            for n, row in enumerate(rows):
                self.draw_row(top + n, row, left)
            self.put(H - 1, 0, " " * W)
            self.draw_row(H - 1, self.caps([("\u2191\u2193", "move"), ("Enter", "start"), ("Esc", "close the menu", "close")], W - 2), self.left)
            try:
                pointer(0)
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
            return [(line[3:], self.at("orange", bold=True))]
        if line.startswith("$ "):
            return [(line, self.at("faint"))]
        m = re.match(r"([A-Z][A-Za-z' ,-]{2,24}[:?])(\s.*)", line)      # "Numbers: press 1 to 9..." in the help
        if m:
            return [(m.group(1), self.at("white", bold=True)), (m.group(2), 0)]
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
                    rows.append([(clean(heads[head]), self.at("orange", bold=True))])
                    self.lines.append(None)
                    seen = head
            on = j == sel
            fill = "lift" if on else "base"
            text = clean(items[i])
            text = (text if len(text) <= w - 6 else text[:w - 6 - len(S["dots"])] + S["dots"]).ljust(w - 6)
            attr = self.at((tint and tint(i)) or "text", fill, on)
            row = [((S["sel"] if on else " ")[:1], self.at("orange", fill, True)), (f"{i + 1:>3}  ", self.at("faint", fill))]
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
        self.on_screen(page=False)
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
                if self.leaves(buf) or k == "^c":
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
                buttons=[("Enter", "Check it" if last else "Next question", "orange"), ("Esc", back[0].upper() + back[1:], "soft")],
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
            if k == "esc" and pick and not self.leaves(buf):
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
            mark, tone = (S["sel"], "orange") if on else (S["ok"], "green") if answer.done else (" ", "faint")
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
            spot[0] = (len(rows) + 1, 2 + wide + 4 + cells(typed[:at]))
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
                rows.append([text("    "), text(ln, "soft")])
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
                    rows.append([text("    "), text(f"{S['sel'] if here else ' '} ", "orange", fill, True), text(f"{i + 1:>{digits}}  ", "faint", fill),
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
        border = self.at("orange", bold=True)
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
            k, y, what = self._mouse_key(self.getkey())
            if k == "mouse" and what in ("click", "double", "right") and not buf.strip() and 2 < y < self.scr.getmaxyx()[0] - 4:
                self.waiting.insert(0, (*self.pointer, what))       # on something behind the question: the question closes, and the click counts there
                k = "esc"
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
                if secret:
                    self.keep_out(buf or default)
                else:
                    self.answered(typed or default)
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
        """level 1: one key or one click. level 2: a red box and two steps, so that nobody deletes something by accident: Y twice, or two
        clicks. Nothing has to be typed. told: [(question, answer)] to show first."""
        title, lines = system.one(title), [ln if ln.startswith((" ", "+", "-")) else system.one(ln) for ln in lines]
        scroll = 0
        red = level >= 2
        tone = "red" if red else "yellow"
        sure = False                                        # red: the first of the two steps is done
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
                        "soft" if ln.startswith(("    ", "This runs: ")) else "text"
                    body.append([(ln, self.at(kind, "panel"))])
            head = shorten(clean(title), w - 8)
            rows = self.box(w, [(f" {head} ", self.at(tone, bold=True))], body or [""], self.at(tone, bold=True))
            scroll, _, view = self.frame(
                self._crumbs("Are you sure?"), rows, scroll=scroll, color=tone, accent=tone,
                buttons=[("Y", f"{yes}: press or click once more" if sure else yes, "red" if sure else "green"), ("N", no, "red")],
                keys=[("Y" if red else "Enter", yes[0].lower() + yes[1:]), ("\u2191\u2193", "scroll"), ("Esc", "change it" if returns else no[0].lower() + no[1:])])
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
            elif k in ("esc", "^c", "place", "n", "N"):
                self.went_back = k not in ("^c", "place", "n", "N")
                self.say("Stopped. Nothing was changed.")
                return False
            elif k in ("y", "Y") or k == "enter" and not red:
                if not red or sure and time.monotonic() - since > 0.4:       # a double click is only one of the two
                    break
                sure, since = True, time.monotonic()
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

    def wheel(self, down):
        """The mouse wheel on a screen with cards or small boxes."""
        scr = self.stack[-1]
        if scr.tiles and scr.box:
            scr.box.sel = max(0, scr.sel - 1)
            sel, scr.scroll = scr.box.turn(scr.scroll, self.fits, down)
            scr.sel = sel + 1
        else:
            self.move("down" if down else "up")

    def move(self, key):
        """Arrow keys on the cards go where they point. They never leave the screen: only Esc goes back."""
        scr = self.stack[-1]
        if not scr.marked:                                   # the first key only shows where they are
            scr.marked = True
            return
        last, sel, cols = len(scr.items) - 1, scr.sel, scr.cols
        if scr.tiles and scr.box and sel:
            to = scr.box.move(key, 0)
            scr.sel = 0 if to is None else to + 1
            return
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
