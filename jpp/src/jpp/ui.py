"""The look of j++: one frame that every screen uses.

From top to bottom: a boxed title with the path to this screen, a status box
(messages and errors show inside it), the screen's own content, the input box,
the L line and the key bar.
"""
import curses
import getpass
import locale
import os
import re
import socket
import textwrap

locale.setlocale(locale.LC_ALL, "")
UTF8 = "UTF-8" in (locale.nl_langinfo(locale.CODESET) or "").upper() or \
       "UTF8" in (locale.nl_langinfo(locale.CODESET) or "").upper()

if UTF8:
    S = dict(tl="\u250c", tr="\u2510", bl="\u2514", br="\u2518", h="\u2500", v="\u2502",
             dot="\u00b7", ok="\u2713", bad="\u2717", dag="\u2020", ddag="\u2021",
             sep="\u203a", sel="\u25b8")
else:
    S = dict(tl="+", tr="+", bl="+", br="+", h="-", v="|", dot="-", ok="OK", bad="X",
             dag="*", ddag="**", sep=">", sel=">")

PLAIN = {"\u00b7": "-", "\u2020": "*", "\u2021": "**", "\u203a": ">", "\u2019": "'", "\u2713": "OK", "\u2717": "X",
         "\u2190": "<-", "\u2191": "^", "\u2193": "v", "\u2192": "->", "\u2026": "..."}


def asc(text):
    if UTF8:
        return text
    for a, b in PLAIN.items():
        text = text.replace(a, b)
    return text


def clean(text):
    """Text that is safe to draw: tabs opened up, colour codes and control characters gone."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", asc(text)).expandtabs(4)
    return "".join(ch if ch.isprintable() else " " for ch in text)


# Words that work on every screen, from the key bar.
WORDS = {"back", "menu", "home", "help", "undo", "search", "exit", "quit", "details", "mouse on", "mouse off", "lock"}

KEYS = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left", curses.KEY_RIGHT: "right",
        curses.KEY_ENTER: "enter", curses.KEY_BACKSPACE: "backspace", curses.KEY_NPAGE: "pgdn",
        curses.KEY_PPAGE: "pgup", curses.KEY_HOME: "home", curses.KEY_END: "end", curses.KEY_F1: "f1",
        curses.KEY_MOUSE: "mouse", curses.KEY_RESIZE: "resize", curses.KEY_BTAB: "btab", curses.KEY_DC: "delete"}
CHARS = {"\n": "enter", "\r": "enter", "\x1b": "esc", "\x7f": "backspace", "\b": "backspace", "\t": "tab"}

FOOT = 5                 # input box, L line, key bar
SMALLEST = (18, 50)      # rows, columns


class Item:
    def __init__(self, num, title, body="", kind="", data=None, mark="", stub=False):
        self.num, self.title, self.body, self.kind, self.data = num, title, body, kind, data
        self.mark, self.stub = mark, stub


class Screen:
    """What to show: numbered boxes under a title. Item 0 is always the status box."""

    def __init__(self, crumbs, lead, items, example="", status="health", note="", legend=False):
        self.crumbs, self.lead, self.example = crumbs, lead, example
        self.items = [Item(None, "status", kind="status")] + items
        self.status, self.note, self.legend = status, note, legend
        self.show = []            # lines to show as they are, like a piece of a settings file
        self.sel = 1 if items else 0
        self.scroll = 0


class Ui:
    """Drawing, keys and questions. App adds what the choices do."""

    def __init__(self, scr):
        self.scr = scr
        self.buf = ""
        self.msg, self.msg_bad, self.details = "", False, None
        self.pending = None          # text typed on a page or list, for the main loop
        self.refused = None
        self.backdrop = None         # (title, rows, status, top right) drawn instead of the screen
        self.regions = []
        self.stack = []
        self.mouse = True

    # ---------- curses setup ----------
    def setup_curses(self):
        curses.curs_set(1)
        self.scr.keypad(True)
        try:
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)
            curses.init_pair(2, curses.COLOR_RED, -1)
            curses.init_pair(3, curses.COLOR_CYAN, -1)
            curses.init_pair(4, curses.COLOR_YELLOW, -1)
        except curses.error:
            pass
        self.set_mouse(self.mouse)
        self.scr.timeout(1000)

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

    def c(self, n):
        try:
            return curses.color_pair(n)
        except curses.error:
            return 0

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
        if k in CHARS:
            return CHARS[k]
        return "^" + chr(ord(k) + 96) if ord(k) < 32 else k

    def getclick(self):
        """(row, column, what) for a mouse event. what: click, double, up, down or None."""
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

    def box(self, width, title, lines, border, title_attr=0, body_attr=0, right=None):
        """Rows of a box; each row is a list of (text, attr). right is (text, attr) for the top right."""
        w = max(width, 8)
        inner = w - 4
        tag = asc(f" {right[0]} ") if right and right[0] else ""
        title = asc(f" {title} ") if title else ""
        if len(title) + len(tag) > w - 4:
            tag, title = "", title[:w - 4]
        fill = w - 3 - len(title) - len(tag) - (1 if tag else 0)
        top = [(S["tl"] + S["h"], border), (title, title_attr or border), (S["h"] * fill, border)]
        if tag:
            top += [(tag, right[1]), (S["h"], border)]
        rows = [top + [(S["tr"], border)]]
        for ln in lines:
            text, attr = ln if isinstance(ln, tuple) else (ln, body_attr)
            rows.append([(S["v"] + " ", border), (asc(text)[:inner].ljust(inner), attr), (" " + S["v"], border)])
        rows.append([(S["bl"] + S["h"] * (w - 2) + S["br"], border)])
        return rows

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
        """What the top right of the title says, longest first; the first that fits is shown."""
        home = os.path.expanduser("~")
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = "?"
        cwd = "~" + cwd[len(home):] if home != "/" and (cwd + "/").startswith(home + "/") else cwd
        who = f"{getpass.getuser()}@{socket.gethostname()}"
        return [f"{who}  {cwd}", cwd, ""]

    def status_base(self, status):
        """[(text, "ok" | "bad" | "plain")] for the status box. App fills this in."""
        return []

    def status_rows(self, status, width, selected=False, most=6):
        lines = []
        bad = False
        for text, mood in self.status_base(status):
            bad = bad or mood == "bad"
            attr = {"ok": self.c(1) | curses.A_BOLD, "bad": self.c(2) | curses.A_BOLD}.get(mood, 0)
            lines += [(ln, attr) for ln in self.wrap(text, width - 4)]
        if self.msg:
            bad = bad or self.msg_bad
            attr = (self.c(2) if self.msg_bad else self.c(3)) | curses.A_BOLD
            text = (S["bad"] + " " if self.msg_bad else "") + self.msg
            rows = self.wrap(text, width - 4)
            room = max(1, most - len(lines))
            if len(rows) > room:
                self.details = self.details or ("Message", self.msg, None)
                rows = rows[:room]
                rows[-1] = rows[-1][:width - 40] + asc("\u2026 Type details to read it all.")
            elif self.details:
                rows[-1:] = self.wrap(rows[-1] + " Type details to read it all.", width - 4)
            lines += [(ln, attr) for ln in rows]
        border = (self.c(2) if bad else self.c(1)) | curses.A_BOLD
        return self.box(width, "Status", lines[:most] or [""], border | (curses.A_REVERSE if selected else 0))

    def frame(self, crumbs, body, lead="", status="health", selected=False, prompt="", buf="", keys=None,
              scroll=0, focus=None, color=3, right=None, hidden=False):
        """Draw a whole screen. Returns (scroll, row where the body starts, body rows that fit)."""
        self.scr.erase()
        H, W = self.scr.getmaxyx()
        if H < SMALLEST[0] or W < SMALLEST[1]:
            self.put(0, 0, "Make the window a bit bigger for j++ (at least 50 x 18).")
            self.scr.refresh()
            return 0, 0, 1
        bw = W - 2
        path = asc(f" {S['sep']} ".join(crumbs))
        room = bw - 4
        if len(path) > room:
            path = asc("\u2026") + path[-(room - 3):]
        side = next((t for t in map(asc, right or self.title_right()) if len(path) + len(t) + 2 <= room), "")
        rows = self.box(bw, "", [(path + " " * (room - len(path) - len(side)) + side,
                                  curses.A_BOLD | self.c(3))], self.c(3))
        if lead:
            rows.append([(" " + clean(lead)[:bw - 2], 0)])
        status_top = len(rows)
        rows += self.status_rows(status, bw, selected, most=max(1, min(6, H - FOOT - len(rows) - 8)))
        top = len(rows)
        for y, row in enumerate(rows):
            self.draw_row(y, row)
        view = max(1, H - FOOT - top)
        if focus:
            if focus[0] < scroll:
                scroll = focus[0]
            elif focus[1] >= scroll + view:
                scroll = focus[1] - view + 1
        scroll = max(0, min(scroll, len(body) - view))
        for n in range(view):
            if scroll + n < len(body):
                self.draw_row(top + n, body[scroll + n])
        if scroll > 0:                    # on the edges of the boxes above and below, over no text
            self.put(top - 1, W - 12, asc(" \u2191 more "), self.c(4) | curses.A_BOLD)
        y = H - FOOT
        shown = "> " + (buf if len(buf) < bw - 8 else "\u2026" + buf[-(bw - 9):])
        for n, r in enumerate(self.box(bw, prompt or "Type in plain English, or a number",
                                       [(shown, curses.A_BOLD)], self.c(color),
                                       self.c(color) | (curses.A_BOLD if color != 3 else 0))):
            self.draw_row(y + n, r)
        if len(body) > scroll + view:
            self.put(y, W - 12, asc(" \u2193 more "), self.c(4) | curses.A_BOLD)
        lbar = ('L  Type any Linux command and it runs as it is. Press L and Enter '
                'for the Linux shell, and "j++" brings you back.')
        if len(lbar) > W - 2:
            lbar = 'L  Linux commands run as typed. L + Enter: Linux shell. "j++" comes back.'
        self.put(H - 2, 1, asc(lbar), curses.A_DIM)
        self.put(H - 1, 1, asc(keys or self.keybar()), self.c(3))
        try:
            curses.curs_set(0 if hidden else 1)
            self.scr.move(y + 1, min(3 + len(asc(shown)), W - 3))
        except curses.error:
            pass
        self.scr.refresh()
        self.status_at = (status_top, top - 1)
        return scroll, top, view

    def keybar(self):
        d = S["dot"]
        return (f"\u2190/Esc back {d} menu {d} help {d} undo {d} search {d} exit {d} "
                f"mouse {'on' if self.mouse else 'off'}")

    # ---------- numbered boxes ----------
    def tag_for(self, item):
        """(text, attr) for the top right of an item's box, or None."""
        return ("soon", curses.A_DIM) if item.stub else None

    def build(self, scr, W):
        """The boxes of a screen, two per row. Returns rows and {item number: where it is}."""
        rows, regions = [], {}
        bw = W - 2
        if scr.note:
            rows += [[(" " + ln, self.c(4))] for ln in self.wrap(scr.note, bw - 2)]
        rows += [[(" " + clean(ln)[:bw - 2], self.c(2) | curses.A_BOLD if ln.startswith(">") else 0)]
                 for ln in scr.show]
        items = list(enumerate(scr.items))[1:]
        cols, gap = (2, 2) if W >= 70 else (1, 0)
        cw = (bw - gap * (cols - 1)) // cols
        for k in range(0, len(items), cols):
            group = items[k:k + cols]
            bodies = [self.wrap(it.body, cw - 4) for _, it in group]
            tallest = max(len(b) for b in bodies)
            start, drawn = len(rows), []
            for (idx, it), body in zip(group, bodies):
                on = scr.sel == idx
                border = (self.c(3) | curses.A_BOLD) if on else 0
                title_attr = (curses.A_REVERSE | curses.A_BOLD) if on else (curses.A_DIM if it.stub else curses.A_BOLD)
                num = f"{it.num}  " if it.num is not None else ""
                drawn.append(self.box(cw, f"{num}{it.title}{it.mark}", body + [""] * (tallest - len(body)), border,
                                      title_attr, curses.A_DIM if it.stub else 0, self.tag_for(it)))
                x0 = len(regions) % cols * (cw + gap)
                regions[idx] = (start, start + tallest + 1, x0, x0 + cw)
            for line in range(tallest + 2):
                row = []
                for n, b in enumerate(drawn):
                    row += ([(" " * gap, 0)] if n else []) + b[line]
                rows.append(row)
        if not items:
            rows.append([(" Nothing here yet.", curses.A_DIM)])
        if scr.example:
            rows.append([(asc(f' Example: "{scr.example}"'), curses.A_DIM)])
        if scr.legend:
            rows.append([(asc(f" {S['dag']} asks first   {S['ddag']} can't be undone: type the name to go ahead"),
                          curses.A_DIM)])
        return rows, regions

    def draw(self, prompt=None, buf=None, color=3, keys=None):
        scr = self.stack[-1]
        W = self.scr.getmaxyx()[1]
        if self.backdrop:                    # a folder is open: keep it on the screen
            crumbs, rows, status, side = self.backdrop
            self.frame(crumbs, rows, "", status, prompt=prompt or "", buf=buf or "", keys=keys, color=color, right=side)
            return
        rows, regions = self.build(scr, W)
        example = f'Type in plain English, like "{scr.example}"' if scr.example else ""
        focus = regions.get(scr.sel)
        if focus and scr.sel == 1:
            focus = (0, focus[1])          # at the first box, also show the note above it
        scr.scroll, top, view = self.frame(
            scr.crumbs, rows, scr.lead, scr.status, scr.sel == 0, prompt or example,
            self.buf if buf is None else buf, keys, scr.scroll, focus[:2] if focus else None, color)
        self.regions = {0: self.status_at + (0, W)}
        for k, (r0, r1, x0, x1) in regions.items():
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
        d = S["dot"]
        while True:
            H, W = self.scr.getmaxyx()
            lines = []
            for raw in clean_lines(text):
                lines += [raw] if len(raw) <= W - 4 else \
                    textwrap.wrap(raw, W - 4, subsequent_indent="  ", replace_whitespace=False,
                                  drop_whitespace=False) or [""]
            rows = [[(" " + ln, 0)] for ln in lines]
            keys = (f"\u2191\u2193 PgUp PgDn scroll {d} Esc, \u2190 or Enter back {d} menu {d} help {d} exit {d} "
                    f"{len(lines)} lines")
            top, _, view = self.frame(self._crumbs(title), rows, f"$ {command}" if command else "", status,
                                      buf=buf, keys=keys, scroll=top)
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

    def pick_rows(self, shown, items, sel):
        """A numbered list as rows, with the chosen line marked."""
        W = self.scr.getmaxyx()[1]
        rows = []
        for j, i in enumerate(shown):
            text = clean(f"{i + 1:>3}  {items[i]}")[:W - 4].ljust(W - 4)
            rows.append([(" " + text, curses.A_REVERSE if j == sel else 0)])
        return rows or [[("  Nothing matches. Backspace to change what you typed.", curses.A_DIM)]]

    def choose(self, title, items, hint="", status="health"):
        """Numbered list. Type a number or part of a name. Returns an index or None."""
        buf, sel, scroll = "", 0, 0
        d = S["dot"]
        while True:
            words = buf.lower().strip()
            shown = [i for i, t in enumerate(items) if words in t.lower()] if words and not words.isdigit() \
                else list(range(len(items)))
            sel = max(0, min(sel, len(shown) - 1))
            scroll, top, view = self.frame(
                self._crumbs(title), self.pick_rows(shown, items, sel), "", status, buf=buf,
                prompt=hint or "Type a number or part of a name, then Enter", scroll=scroll, focus=(sel, sel),
                keys=f"\u2191\u2193 move {d} Enter pick {d} Esc or \u2190 back {d} menu {d} help {d} exit")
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
                elif words in WORDS:
                    self.pending = words if words != "back" else None
                    return None
            elif k == "down":
                sel += 1
            elif k == "up":
                sel = max(0, sel - 1)
            elif k == "pgdn":
                sel += view
            elif k == "pgup":
                sel = max(0, sel - view)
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
            self.draw(prompt=question + (f" (Enter for {default})" if default else ""), buf=buf, color=4,
                      keys=f"Enter to go ahead {S['dot']} Esc to stop")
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
        color = 2 if red else 4
        d = S["dot"]
        while True:
            W = self.scr.getmaxyx()[1]
            body = [ln for text in lines for ln in self.wrap_code(text, W - 6)]
            head = (f"{S['ddag']} Can't be undone: " if red else f"{S['dag']} ") + title
            rows = self.box(W - 2, head, body or [""], self.c(color) | curses.A_BOLD, self.c(color) | curses.A_BOLD)
            scroll, _, view = self.frame(
                self._crumbs("Are you sure?"), rows, buf=buf, scroll=scroll, color=color, hidden=not red,
                prompt=f"Type {name} and Enter to go ahead" if red else "Press y or Enter to go ahead",
                keys=(f"Esc to stop {d} " if red else f"y go ahead {d} n or Esc stop {d} ") + "\u2191\u2193 scroll")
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
            if r0 <= y <= r1 and x0 <= x - 1 < x1:
                return idx
        return None

    def move(self, d):
        scr = self.stack[-1]
        scr.sel = (scr.sel + d) % len(scr.items)


def clean_lines(text):
    return [clean(ln) for ln in (text or "").replace("\r\n", "\n").split("\n")] or [""]
