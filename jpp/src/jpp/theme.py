"""Colours, characters and the terminal itself.

j++ is made for PuTTY first. PuTTY says it is a plain "xterm", which officially has 8
colours, and its usual fonts miss many symbols. So j++ asks the terminal what it is, and
keeps to characters that PuTTY's standard font (Courier New) really has.
"""
import curses
import locale
import os
import re
import select
import sys
import termios
import time
import tty

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:            # the server doesn't have the language that the terminal asked for
    try:
        locale.setlocale(locale.LC_ALL, "C.UTF-8")
    except locale.Error:
        pass
UTF8 = "UTF8" in (locale.nl_langinfo(locale.CODESET) or "").upper().replace("-", "")

# ---------- characters ----------

SQUARE = dict(tl="\u250c", tr="\u2510", bl="\u2514", br="\u2518")
ROUND = dict(tl="\u256d", tr="\u256e", bl="\u2570", br="\u256f")
UNICODE = dict(SQUARE, h="\u2500", v="\u2502", dot="\u00b7", ok="\u25cf", bad="\u25cf", dag="\u2020", ddag="\u2021",
               sep="\u203a", sel="\u25ba", on="\u25cf", full="\u2588", rest="\u2591", dots="\u2026")
ASCII = dict(tl="+", tr="+", bl="+", br="+", h="-", v="|", dot="-", ok="OK", bad="X", dag="*", ddag="**", sep=">",
             sel=">", on="*", full="#", rest=".", dots="...")
S = dict(UNICODE if UTF8 else ASCII)

PLAIN = {"\u00b7": "-", "\u2020": "*", "\u2021": "**", "\u203a": ">", "\u2019": "'", "\u2713": "OK", "\u2717": "X",
         "\u2190": "<-", "\u2191": "^", "\u2193": "v", "\u2192": "->", "\u2026": "...", "\u25cf": "*", "\u25ba": ">",
         "\u2588": "#", "\u2591": ".", "\u2500": "-", "\u2502": "|", "\u201c": '"', "\u201d": '"', "\u2018": "'",
         "\u2013": "-", "\u2014": "-", "\u2022": "*"}
_plain = not UTF8


def asc(text):
    """The text, in characters this terminal can show."""
    if _plain:
        for a, b in PLAIN.items():
            text = text.replace(a, b)
    return text


def characters(corners):
    """corners: "round", "square" or "plain" (no line characters at all)."""
    global _plain
    _plain = corners == "plain" or not UTF8
    S.clear()
    S.update(ASCII if _plain else UNICODE)
    if not _plain and corners == "round":
        S.update(ROUND)


# ---------- which terminal is this? ----------

class Terminal:
    """kind: "putty", "linux" (the server's own screen) or "other"."""

    def __init__(self, kind="other", utf8=True, typed=""):
        self.kind, self.utf8, self.typed = kind, utf8, typed


_DA2 = re.compile(r"\x1b\[>([\d;]*)c")
_DA1 = re.compile(r"\x1b\[\?[\d;]*c")
_CURSOR = re.compile(r"\x1b\[(\d+);(\d+)R")


def read_answers(text):
    """What the terminal's answers say about it."""
    who, where = _DA2.search(text), _CURSOR.search(text)
    kind = "putty" if who and who.group(1).startswith("0;136") else "other"
    # The test letter takes two columns when the terminal doesn't read UTF-8.
    utf8 = where.group(2) != "3" if where else True
    rest = _CURSOR.sub("", _DA1.sub("", _DA2.sub("", text)))
    return Terminal(kind, utf8, "".join(ch for ch in rest if ch.isprintable()))


def ask_terminal(patience=1.0):
    """Ask the terminal who it is and whether it reads UTF-8. Never waits longer than patience."""
    if os.environ.get("TERM", "") in ("linux", "dumb", ""):
        return Terminal("linux")
    try:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
    except (OSError, ValueError, termios.error):
        return Terminal()
    text = ""
    try:
        tty.setraw(fd, termios.TCSANOW)
        # who are you; where is the cursor after one accented letter; wipe it; basic question, always answered
        os.write(sys.stdout.fileno(), b"\x1b[>c\r\xc3\xa9\x1b[6n\r\x1b[K\x1b[c")
        end = time.monotonic() + patience
        while not _DA1.search(text):
            left = end - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                break
            text += os.read(fd, 1024).decode("utf-8", "replace")
    except OSError:
        pass
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, old)
    return read_answers(text)


def better_term(term):
    """The name to give curses. PuTTY and most others say "xterm" but can do 256 colours."""
    names = {"xterm": ["xterm-256color"], "putty": ["putty-256color", "xterm-256color"], "xterm-color": ["xterm-256color"],
             "screen": ["screen-256color"], "tmux": ["tmux-256color", "screen-256color"]}.get(term, [])
    for name in names + [term, "xterm-256color", "xterm", "vt100"]:
        try:
            curses.setupterm(name, sys.__stdout__.fileno())
            return name
        except (curses.error, OSError, ValueError):
            continue
    return term


# ---------- colours ----------

# 256-colour numbers, close to the Catppuccin Mocha palette.
FULL = dict(base=234, panel=235, lift=236, chip=237, cap=239, text=189, soft=146, faint=103, line=60, track=240,
            dark=233, blue=111, peach=216, yellow=222, pink=218, teal=116, green=150, red=211, mauve=183, white=231,
            sky=117, coral=209, lime=192, rose=175)
# The 8 standard colours: (number, bold). Plain dark blue can't be read on black, so it is never used for text.
SIMPLE = dict(text=(-1, 0), soft=(-1, 0), faint=(-1, 0), line=(-1, 0), track=(-1, 0), white=(7, 1),
              blue=(6, 1), peach=(3, 0), yellow=(3, 1), pink=(5, 1), teal=(6, 0), green=(2, 1), red=(1, 1), mauve=(5, 0),
              sky=(6, 1), coral=(3, 0), lime=(2, 1), rose=(5, 1))
ACCENTS = ("blue", "peach", "yellow", "pink", "teal", "green", "red", "mauve", "sky", "coral", "lime", "rose")      # areas 1 to 12


class Colours:
    """Colour attributes by name: at("mauve"), at("text", "lift"), at("dark", "blue", bold=True)."""

    def __init__(self):
        self.depth, self.pairs = 0, {}

    def start(self, simple=False):
        self.pairs.clear()
        self.depth = 0
        try:
            curses.start_color()
            curses.use_default_colors()
            self.depth = 256 if curses.COLORS >= 256 and not simple else 8 if curses.COLORS >= 8 else 0
        except curses.error:
            pass

    def _pair(self, fg, bg):
        if (fg, bg) not in self.pairs:
            number = len(self.pairs) + 1
            try:
                curses.init_pair(number, fg, bg)
            except (curses.error, ValueError):
                return 0
            self.pairs[fg, bg] = number
        return curses.color_pair(self.pairs[fg, bg])

    def at(self, fg="text", bg="base", bold=False):
        extra = curses.A_BOLD if bold else 0
        if self.depth == 256:
            return self._pair(FULL[fg], FULL[bg]) | extra
        if fg == "dark" or bg == "cap":                    # black text on a coloured tile or a light key cap
            if self.depth == 0:
                return curses.A_REVERSE
            return self._pair(0, 7 if bg == "cap" else SIMPLE[bg][0])       # bold black would turn grey in PuTTY
        if bg == "lift":
            extra |= curses.A_BOLD
        if self.depth == 0:
            return extra
        number, bright = SIMPLE[fg]
        return self._pair(number, -1) | (extra | curses.A_BOLD if bright else extra)
