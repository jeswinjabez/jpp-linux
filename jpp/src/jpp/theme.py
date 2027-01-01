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
UNICODE = dict(SQUARE, h="\u2500", v="\u2502", dot="\u00b7", ok="\u25cf", bad="\u25cf",
               sep="\u203a", sel="\u25ba", on="\u25cf", full="\u2588", rest="\u2591", dots="\u2026", high="\u02d9", full_dot="\u2022", empty="\u00b7",
               find="\u25cb\u2500", back="\u25c4", play="\u25ba", text="\u2261", up="\u2191", down="\u2193", above="\u25b2", below="\u25bc", star="\u2022", bullet="\u2022", gear="\u263c")
ASCII = dict(tl="+", tr="+", bl="+", br="+", h="-", v="|", dot="-", ok="OK", bad="X", sep=">",
             sel=">", on="*", full="#", rest=".", dots="...", high="'", full_dot="#", empty=".", find="o-", back="<", play=">", text="=", up="^", down="v", above="^", below="v", star="*", bullet="*", gear="%")
S = dict(UNICODE if UTF8 else ASCII)

PLAIN = {"\u00b7": "-", "\u2020": "*", "\u2021": "**", "\u203a": ">", "\u2019": "'", "\u2713": "OK", "\u2717": "X",
         "\u2190": "<-", "\u2191": "^", "\u2193": "v", "\u2192": "->", "\u2026": "...", "\u25cf": "*", "\u25ba": ">",
         "\u2588": "#", "\u2591": ".", "\u2500": "-", "\u2502": "|", "\u201c": '"', "\u201d": '"', "\u2018": "'",
         "\u2013": "-", "\u2014": "-", "\u2022": "*", "\u25c4": "<", "\u2261": "=", "\u02d9": "'", "\u25cb": "o", "\u263c": "%"}
_plain = not UTF8
_fine = False                   # dots in Braille letters, 8 in each. PuTTY's usual fonts don't have them


def fine_dots():
    return _fine and not _plain


def asc(text):
    """The text, in characters this terminal can show."""
    if _plain:
        for a, b in PLAIN.items():
            text = text.replace(a, b)
    return text


def characters(corners, fine=False):
    """corners: "round", "square" or "plain" (no line characters at all). fine: small dots, for a font that has them."""
    global _plain, _fine
    _plain, _fine = corners == "plain" or not UTF8, fine
    S.clear()
    S.update(ASCII if _plain else UNICODE)
    if not _plain and corners == "round":
        S.update(ROUND)
    if fine_dots():
        S.update(find="\u282a\u2895", star="\u2605")


# ---------- which terminal is this? ----------

class Terminal:
    """kind: "putty", "windows" (the command prompt and Windows Terminal), "linux" (the server's own screen) or "other".
    dots: surely has the small dots, because it borrows them from another font when its own doesn't have them."""

    def __init__(self, kind="other", utf8=True, typed="", dots=None):
        self.kind, self.utf8, self.typed = kind, utf8, typed
        self.dots = kind == "other" if dots is None else dots


_DA2 = re.compile(r"\x1b\[>([\d;]*)c")
_DA1 = re.compile(r"\x1b\[\?[\d;]*c")
_CURSOR = re.compile(r"\x1b\[(\d+);(\d+)R")


def read_answers(text):
    """What the terminal's answers say about it."""
    who, where = _DA2.search(text), _CURSOR.search(text)
    who = who.group(1) if who else ""
    kind = "putty" if who.startswith("0;136") else "windows" if who.startswith("0;10;") else "other"
    # The test letter takes two columns when the terminal doesn't read UTF-8.
    utf8 = where.group(2) != "3" if where else True
    rest = _CURSOR.sub("", _DA1.sub("", _DA2.sub("", text)))
    # The old command prompt says "?1;0c". Windows Terminal has a longer answer, or leaves its name in the environment.
    first = _DA1.search(text)
    dots = kind == "other" or kind == "windows" and bool(os.environ.get("WT_SESSION") or first and first.group(0) != "\x1b[?1;0c")
    return Terminal(kind, utf8, "".join(ch for ch in rest if ch.isprintable()), dots)


def ask_terminal(patience=1.0, first=b""):
    """Ask the terminal who it is and whether it reads UTF-8. Never waits longer than patience. first: what to send before that."""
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
        os.write(sys.stdout.fileno(), first + b"\x1b[>c\r\xc3\xa9\x1b[6n\r\x1b[K\x1b[c")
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

# 256-colour numbers: orange and white on pitch black. Only what is chosen has a grey ground. Red is only for what is wrong
# or more than 80% full, green only for what is on. The names that start with "ink" are for the page of the text window:
# dark letters on light paper, like in a word processor.
FULL = dict(base=16, panel=16, lift=236, chip=237, text=254, soft=250, faint=242, line=237, track=237,
            dark=16, orange=202, white=254, yellow=220, green=77, red=196,
            paper=254, mark=153, ink=235, ink_soft=243, ink_name=24, ink_red=124, ink_yellow=94, ink_green=22)
# The 8 standard colours: (number, bold). Plain dark blue can't be read on black, so it is never used for text.
SIMPLE = dict(text=(-1, 0), soft=(-1, 0), faint=(-1, 0), line=(-1, 0), track=(-1, 0), white=(7, 1),
              orange=(3, 0), yellow=(3, 1), green=(2, 1), red=(1, 1),
              ink=(0, 0), ink_soft=(0, 0), ink_name=(4, 0), ink_red=(1, 0), ink_yellow=(0, 0), ink_green=(2, 0))


class Colours:
    """Colour attributes by name: at("green"), at("text", "lift"), at("dark", "orange", bold=True)."""

    def __init__(self):
        self.depth, self.pairs, self.pictures = 0, {}, set()

    def start(self, simple=False):
        self.pairs.clear()
        self.pictures.clear()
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

    def free(self, fg, bg):
        """Two of the 256 colours that the look of j++ doesn't have, for pictures. Terminals know 255 pairs, so the oldest picture makes room."""
        if (fg, bg) not in self.pairs and len(self.pairs) >= 250:
            old = next((k for k in self.pairs if k in self.pictures), None)
            if old is None:
                return 0
            number = self.pairs.pop(old)
            self.pictures.discard(old)
            try:
                curses.init_pair(number, fg, bg)
            except (curses.error, ValueError):
                return 0
            self.pairs[fg, bg] = number
        found = self._pair(fg, bg)
        self.pictures.add((fg, bg))
        return found

    def at(self, fg="text", bg="base", bold=False):
        extra = curses.A_BOLD if bold else 0
        if self.depth == 256:
            return self._pair(FULL[fg], FULL[bg]) | extra
        if bg in ("paper", "mark"):                        # the page of the text window: black on white, and what is marked the other way round
            if self.depth == 0:
                return curses.A_REVERSE if bg == "paper" else curses.A_NORMAL
            return self._pair(SIMPLE[fg][0], 7) if bg == "paper" else self._pair(7, 4)
        if fg == "dark":                                   # black text on a coloured tile
            if self.depth == 0:
                return curses.A_REVERSE
            return self._pair(0, SIMPLE[bg][0])            # bold black would turn grey in PuTTY
        if bg == "lift":
            extra |= curses.A_BOLD
        if self.depth == 0:
            return extra
        number, bright = SIMPLE[fg]
        return self._pair(number, -1) | (extra | curses.A_BOLD if bright else extra)
