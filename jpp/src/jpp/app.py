"""j++: the home screen, the eight areas, plain-English input and Linux passthrough."""
import curses
import getpass
import json
import locale
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time

from . import __version__, actions, history, match, spec, system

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


def asc(text):
    if UTF8:
        return text
    return (text.replace("\u00b7", "-").replace("\u2020", "*").replace("\u2021", "**")
            .replace("\u203a", ">").replace("\u2019", "'").replace("\u2713", "OK")
            .replace("\u2717", "X"))


SETTINGS = os.path.expanduser("~/.config/jpp/settings.json")

KEY_WORDS = {"back", "menu", "home", "help", "undo", "search", "exit", "quit"}
BUILTINS = {"cd", "export", "echo", "source", ".", "alias", "unset", "set", "pwd", "type",
            "ulimit", "umask", "jobs", "fg", "bg", "wait", "read", "printf", "[", "true",
            "false", "exec", "sudo"}
ENGLISH = {"install", "find", "who", "last", "top", "free", "test", "time", "date", "users",
           "groups", "kill", "host", "ping", "watch", "sort", "yes", "more", "less", "look",
           "see", "mail", "write", "show", "check", "stop", "start", "restart", "list",
           "what", "which", "open", "run", "clean", "update", "add", "remove", "make", "turn"}
FULLSCREEN = {"top", "htop", "btop", "nano", "vi", "vim", "nvim", "less", "more", "man", "ssh",
              "tmux", "screen", "mc", "watch", "emacs", "bash", "sh", "zsh", "python3"}
DANGER = [r"\brm\s+(\S+\s+)*-\S*[rR]", r"\brm\s+(\S+\s+)*--recursive", r"\bmkfs(\.\w+)?\b",
          r"\bdd\b.*\bof=/dev/", r"\bwipefs\b", r"\bshred\b",
          r">\s*/dev/(sd|vd|nvme|hd|mmcblk|xvd)"]
STRONG_SHELL = re.compile(r"[|><;`]|&&|\$\(")


def load_settings():
    try:
        with open(SETTINGS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(data):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS, "w") as f:
        json.dump(data, f, indent=2)


class Item:
    def __init__(self, num, title, body="", kind="", data=None, mark="", stub=False, desc=""):
        self.num, self.title, self.body, self.kind, self.data = num, title, body, kind, data
        self.mark, self.stub, self.desc = mark, stub, desc


class Screen:
    def __init__(self, crumbs, lead, layout, items, example="", status=None, note=""):
        self.crumbs, self.lead, self.layout, self.items = crumbs, lead, layout, items
        self.example, self.status, self.note = example, status, note
        self.sel = next((i for i, it in enumerate(items) if it.kind != "status"), 0)
        self.scroll = 0


def mark_for(level):
    return {1: " " + S["dag"], 2: " " + S["ddag"]}.get(level, "")


def option_items(options, more=None, start=1):
    items = []
    for i, o in enumerate(options[:8]):
        items.append(Item(start + i, o["label"], kind="option", data=o, mark=mark_for(o["level"]),
                          stub=o["action"] is None, desc=o["desc"]))
    if more:
        items.append(Item(9, "More", ", ".join(m["label"] for m in more[:4]), kind="more", data=more,
                          desc=", ".join(m["label"] for m in more[:3])))
    return items


class App:
    def __init__(self, scr):
        self.scr = scr
        self.settings = load_settings()
        self.mouse = self.settings.get("mouse", True)
        self.buf = ""
        self.msg, self.msg_bad = "", False
        self.health_cache, self.health_time = None, 0
        self.regions = []
        self.stack = [self.home()]
        self.last_click = 0
        os.environ["JPP_RUNNING"] = "1"
        self.setup_curses()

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
            curses.init_pair(5, curses.COLOR_WHITE, curses.COLOR_RED)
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

    # ---------- screens ----------
    def health(self, force=False):
        if force or self.health_cache is None or time.time() - self.health_time > 20:
            self.health_cache = system.health()
            self.health_time = time.time()
        return self.health_cache

    def health_line(self):
        ok, problems, disk, mem = self.health()
        tail = f"Disk {disk}% {S['dot']} Memory {mem}%"
        if ok:
            return f"{S['ok']} All good {S['dot']} {tail}", True
        first = problems[0]["text"]
        more = f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""
        return f"{S['bad']} {first}{more} {S['dot']} {tail}   Enter for fixes", False

    def home(self):
        items = [Item(None, "status", kind="status")]
        for a in spec.AREAS:
            items.append(Item(a["num"], a["name"], a["items"], kind="area", data=a))
        s = Screen(["j++"], "Pick an area, or type what you need.", "boxes", items,
                   example="show my sites", status="health")
        return s

    def area_screen(self, a):
        items = []
        for i, sub in enumerate(a["subs"]):
            items.append(Item(i + 1, sub["name"], sub["items"], kind="sub", data=(a, sub)))
        if a["more"]:
            items.append(Item(9, "More", " \u00b7 ".join(m["label"] for m in a["more"]), kind="more",
                              data=a["more"]))
        status = "health" if a["status"] == "upkeep" else ("web" if a["status"] == "websites" else None)
        if status == "health":
            items.insert(0, Item(None, "status", kind="status"))
        note = "" if a["status"] else "Not built yet in this test version: these screens show the plan, and each option tells you the Linux command to use for now."
        return Screen(["j++", a["name"]], a["lead"], "boxes", items, example=a["example"],
                      status=status, note=note)

    def sub_screen(self, a, sub):
        items = option_items(sub["options"], sub["more"])
        note = ""
        if not sub["options"]:
            note = "This screen comes in a later version of j++."
        elif all(o["action"] is None for o in sub["options"]):
            note = "Options marked (soon) show the Linux command to use for now."
        return Screen(["j++", a["name"], sub["name"]], sub["items"], "list", items,
                      example=sub["example"], note=note)

    def more_screen(self, crumbs, more):
        items = option_items(more)
        return Screen(crumbs + ["More"], "More options", "list", items)

    # ---------- drawing ----------
    def wrap(self, text, width):
        return textwrap.wrap(asc(text), max(width, 5)) or [""]

    def box(self, width, title, lines, border, title_attr=0, body_attr=0, right=""):
        """Return rows; each row is a list of (text, attr)."""
        w = max(width, 8)
        inner = w - 4
        top_title = asc(f" {title} ") if title else ""
        if len(top_title) > w - 4:
            top_title = top_title[:w - 4]
        rows = [[(S["tl"] + S["h"], border), (top_title, title_attr or border),
                 (S["h"] * (w - 3 - len(top_title)) + S["tr"], border)]]
        for ln in lines:
            if isinstance(ln, tuple):
                text, attr = ln
            else:
                text, attr = ln, body_attr
            text = asc(text)[:inner]
            rows.append([(S["v"] + " ", border), (text.ljust(inner), attr), (" " + S["v"], border)])
        rows.append([(S["bl"] + S["h"] * (w - 2) + S["br"], border)])
        return rows

    def build(self, scr, W):
        """Lay out the body. Returns rows and item regions."""
        rows, regions = [], {}
        user = getpass.getuser()
        host = socket.gethostname()
        cwd = os.getcwd().replace(os.path.expanduser("~"), "~", 1)
        bw = W - 2
        crumbs = f" {S['sep']} ".join(scr.crumbs)
        right = f"{user}@{host}  {cwd}"
        title_text = crumbs + " " * max(1, bw - 4 - len(crumbs) - len(right)) + right
        for r in self.box(bw, "", [(title_text, curses.A_BOLD | self.c(3))], self.c(3)):
            rows.append(r)
        rows.append([(" " + asc(scr.lead), 0)])
        if scr.status == "health":
            text, ok = self.health_line()
            idx = next(i for i, it in enumerate(scr.items) if it.kind == "status")
            selected = scr.sel == idx
            attr = (self.c(1) if ok else self.c(2)) | curses.A_BOLD
            border = attr if not selected else attr | curses.A_REVERSE
            start = len(rows)
            for r in self.box(bw, "Status", [(text, attr)], border):
                rows.append(r)
            regions[idx] = (start, len(rows) - 1, 0, bw)
        elif scr.status == "web":
            ws = system.web_server()
            if ws:
                st = system.is_active(ws)
                ok = st == "active"
                sites = system.nginx_sites() if ws == "nginx" else []
                on = sum(1 for s in sites if s[1])
                text = (f"{S['ok'] if ok else S['bad']} {ws} {'running' if ok else st} {S['dot']} "
                        f"{len(sites)} sites, {on} on")
            else:
                ok, text = True, f"No web server yet {S['dot']} type: install web server"
            attr = (self.c(1) if ok else self.c(2)) | curses.A_BOLD
            for r in self.box(bw, "Status", [(text, attr)], attr):
                rows.append(r)
        if scr.note:
            for ln in self.wrap(scr.note, bw - 2):
                rows.append([(" " + ln, self.c(4))])
        rows.append([])
        items = [(i, it) for i, it in enumerate(scr.items) if it.kind != "status"]
        if scr.layout == "boxes":
            cols = 2 if W >= 90 else 1
            gap = 2
            cw = (bw - gap * (cols - 1)) // cols
            for k in range(0, len(items), cols):
                group = items[k:k + cols]
                boxes = []
                bodies = [self.wrap(it.body, cw - 4) for _, it in group]
                tallest = max(len(b) for b in bodies)
                for (idx, it), body in zip(group, bodies):
                    selected = scr.sel == idx
                    border = (self.c(3) | curses.A_BOLD) if selected else 0
                    tattr = (curses.A_REVERSE | curses.A_BOLD) if selected else curses.A_BOLD
                    body = body + [""] * (tallest - len(body))
                    boxes.append((idx, self.box(cw, f"{it.num}  {it.title}", body, border, tattr)))
                height = max(len(b[1]) for b in boxes)
                start = len(rows)
                for line_no in range(height):
                    row = []
                    for n, (idx, b) in enumerate(boxes):
                        if n:
                            row.append((" " * gap, 0))
                        if line_no < len(b):
                            row.extend(b[line_no])
                        else:
                            row.append((" " * cw, 0))
                    rows.append(row)
                for n, (idx, b) in enumerate(boxes):
                    x0 = n * (cw + gap)
                    regions[idx] = (start, start + len(b) - 1, x0, x0 + cw)
        else:
            lines = []
            label_w = max([len(asc(it.title + it.mark)) for _, it in items] + [10]) + 2
            for idx, it in items:
                desc = it.desc
                if it.stub:
                    desc = (desc + "  " if desc else "") + "(soon)"
                text = f"{it.num:>2}  {asc(it.title + it.mark).ljust(label_w)}{asc(desc)}"
                selected = scr.sel == idx
                attr = curses.A_REVERSE if selected else (curses.A_DIM if it.stub else 0)
                lines.append((idx, text, attr))
            if not lines:
                lines.append((None, "Nothing here yet.", curses.A_DIM))
            start = len(rows)
            boxed = self.box(bw, scr.crumbs[-1], [(t, a) for _, t, a in lines], self.c(3),
                             self.c(3) | curses.A_BOLD)
            rows.extend(boxed)
            for n, (idx, t, a) in enumerate(lines):
                if idx is not None:
                    regions[idx] = (start + 1 + n, start + 1 + n, 0, bw)
        if scr.example:
            rows.append([(f' Example: "{scr.example}"', curses.A_DIM)])
        legend = f" {S['dag']} asks first   {S['ddag']} can't be undone: type the name to go ahead"
        if scr.layout == "list":
            rows.append([(asc(legend), curses.A_DIM)])
        return rows, regions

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

    FOOT = 6

    def footer(self, H, W, prompt_title=None):
        y = H - self.FOOT
        self.put(y, 1, asc(self.msg)[:W - 2], (self.c(2) if self.msg_bad else self.c(1)) | curses.A_BOLD)
        example = self.stack[-1].example if self.stack else ""
        t = prompt_title or (f'Type in plain English, like "{example}"' if example
                             else "Type in plain English, or a number")
        rows = self.box(W - 2, t, [("> " + self.buf, curses.A_BOLD)], self.c(3), self.c(3))
        for n, r in enumerate(rows):
            self.draw_row(y + 1 + n, r)
        lbar = ('L  Type any Linux command and it runs as it is. Press L and Enter '
                'for the Linux shell, and "j++" brings you back.')
        if len(lbar) > W - 2:
            lbar = 'L  Linux commands run as typed. L + Enter: Linux shell. "j++" comes back.'
        self.put(H - 2, 1, asc(lbar), curses.A_DIM)
        keys = (f"\u2190/Esc back {S['dot']} menu {S['dot']} help {S['dot']} undo {S['dot']} "
                f"search {S['dot']} exit" + (f"   {S['dot']} mouse on" if self.mouse else ""))
        self.put(H - 1, 1, asc(keys), self.c(3))
        cx = min(1 + 2 + 2 + len(self.buf), W - 2)
        try:
            self.scr.move(y + 2, cx)
        except curses.error:
            pass

    def draw(self):
        self.scr.erase()
        H, W = self.scr.getmaxyx()
        if H < 18 or W < 50:
            self.put(0, 0, "Make the window a bit bigger for j++ (at least 50 x 18).")
            self.scr.refresh()
            return
        scr = self.stack[-1]
        rows, regions = self.build(scr, W)
        body_h = H - self.FOOT
        if scr.sel in regions:
            r0, r1 = regions[scr.sel][:2]
            if r0 < scr.scroll:
                scr.scroll = max(0, r0 - 1)
            elif r1 >= scr.scroll + body_h:
                scr.scroll = r1 - body_h + 2
        scr.scroll = max(0, min(scr.scroll, max(0, len(rows) - body_h + 1)))
        for n in range(body_h):
            i = scr.scroll + n
            if i < len(rows):
                self.draw_row(n, rows[i])
        if scr.scroll > 0:
            self.put(0, W - 12, " \u2191 more ", curses.A_DIM)
        if len(rows) > scr.scroll + body_h:
            self.put(body_h - 1, W - 12, asc(" \u2193 more "), curses.A_DIM)
        self.regions = {k: (r0 - scr.scroll, r1 - scr.scroll, x0, x1)
                        for k, (r0, r1, x0, x1) in regions.items()}
        self.footer(H, W)
        self.scr.refresh()

    # ---------- ui methods used by actions ----------
    def say(self, text, bad=False):
        self.msg, self.msg_bad = text, bad
        self.draw()

    def page(self, title, text, command=None):
        lines = []
        H, W = self.scr.getmaxyx()
        for raw in asc(text).expandtabs(4).splitlines() or [""]:
            if len(raw) <= W - 6:
                lines.append(raw)
            else:
                lines.extend(textwrap.wrap(raw, W - 6, subsequent_indent="  ",
                                           replace_whitespace=False, drop_whitespace=False) or [""])
        top = 0
        while True:
            H, W = self.scr.getmaxyx()
            self.scr.erase()
            view = H - 4
            rows = self.box(W - 2, title, [], self.c(3), self.c(3) | curses.A_BOLD)
            self.draw_row(0, rows[0])
            for n in range(view):
                if top + n < len(lines):
                    self.put(1 + n, 2, lines[top + n])
            pos = f"{min(top + view, len(lines))}/{len(lines)}"
            foot = f"\u2191\u2193 PgUp PgDn scroll {S['dot']} Esc, \u2190 or Enter back {S['dot']} {pos}"
            if command:
                self.put(H - 3, 1, asc("$ " + command)[:W - 2], curses.A_DIM)
            self.put(H - 2, 1, asc(foot), self.c(3))
            self.scr.refresh()
            k = self.getkey()
            if k in (27, curses.KEY_LEFT, 10, 13, curses.KEY_ENTER, ord("q")):
                break
            elif k == curses.KEY_DOWN or k == getattr(curses, "BUTTON5_PRESSED", -9):
                top = min(top + 1, max(0, len(lines) - view))
            elif k == curses.KEY_UP:
                top = max(0, top - 1)
            elif k in (curses.KEY_NPAGE, ord(" ")):
                top = min(top + view, max(0, len(lines) - view))
            elif k == curses.KEY_PPAGE:
                top = max(0, top - view)
            elif k == curses.KEY_HOME:
                top = 0
            elif k == curses.KEY_END:
                top = max(0, len(lines) - view)
            elif k == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()
                    if bstate & getattr(curses, "BUTTON4_PRESSED", 0):
                        top = max(0, top - 3)
                    elif bstate & getattr(curses, "BUTTON5_PRESSED", 0):
                        top = min(top + 3, max(0, len(lines) - view))
                except curses.error:
                    pass
        self.draw()

    def getkey(self):
        while True:
            try:
                k = self.scr.get_wch()
            except curses.error:
                continue
            except KeyboardInterrupt:
                return 27
            if isinstance(k, str):
                return ord(k) if len(k) == 1 else 0
            return k

    def choose(self, title, items, hint=""):
        """Numbered list. Type a number or part of a name. Returns an index or None."""
        buf, sel, top = "", 0, 0
        while True:
            H, W = self.scr.getmaxyx()
            words = buf.lower().strip()
            if words and not words.isdigit():
                shown = [i for i, t in enumerate(items) if words in t.lower()]
            else:
                shown = list(range(len(items)))
            sel = max(0, min(sel, len(shown) - 1))
            view = H - 7
            if sel < top:
                top = sel
            elif sel >= top + view:
                top = sel - view + 1
            self.scr.erase()
            self.draw_row(0, self.box(W - 2, title, [], self.c(3), self.c(3) | curses.A_BOLD)[0])
            for n in range(view):
                j = top + n
                if j >= len(shown):
                    break
                i = shown[j]
                attr = curses.A_REVERSE if j == sel else 0
                self.put(1 + n, 2, asc(f"{i + 1:>3}  {items[i]}")[:W - 4].ljust(W - 4), attr)
            if not shown:
                self.put(2, 2, "Nothing matches. Backspace to change what you typed.", curses.A_DIM)
            self.put(H - 5, 1, asc(hint or "Type a number or part of a name, then Enter."), curses.A_DIM)
            rows = self.box(W - 2, "Pick one", [("> " + buf, curses.A_BOLD)], self.c(3), self.c(3))
            for n, r in enumerate(rows):
                self.draw_row(H - 4 + n, r)
            self.put(H - 1, 1, asc(f"\u2191\u2193 move {S['dot']} Enter pick {S['dot']} Esc or \u2190 back"), self.c(3))
            try:
                self.scr.move(H - 3, min(5 + len(buf), W - 2))
            except curses.error:
                pass
            self.scr.refresh()
            k = self.getkey()
            if k in (27, curses.KEY_LEFT):
                return None
            if k in (10, 13, curses.KEY_ENTER):
                if words.isdigit():
                    n = int(words) - 1
                    if 0 <= n < len(items):
                        return n
                    buf = ""
                    continue
                if shown:
                    return shown[sel]
            elif k == curses.KEY_DOWN:
                sel += 1
            elif k == curses.KEY_UP:
                sel -= 1
            elif k == curses.KEY_NPAGE:
                sel += view
            elif k == curses.KEY_PPAGE:
                sel -= view
            elif k in (curses.KEY_BACKSPACE, 127, 8):
                buf = buf[:-1]
            elif k == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, b = curses.getmouse()
                    j = top + my - 1
                    if 0 <= my - 1 < view and j < len(shown):
                        if b & curses.BUTTON1_DOUBLE_CLICKED:
                            return shown[j]
                        sel = j
                except curses.error:
                    pass
            elif 32 <= k < 0x110000 and k != 127:
                buf += chr(k)
                if buf.isdigit() and len(items) < 10 and len(buf) == 1 and int(buf) >= 1:
                    if int(buf) <= len(items):
                        return int(buf) - 1

    def ask(self, question, default=""):
        buf = ""
        while True:
            H, W = self.scr.getmaxyx()
            self.draw()
            y = H - self.FOOT
            self.put(y, 1, " " * (W - 2))
            rows = self.box(W - 2, asc(question) + (f" (Enter for {default})" if default else ""),
                            [("> " + buf, curses.A_BOLD)], self.c(4) | curses.A_BOLD, self.c(4) | curses.A_BOLD)
            for n, r in enumerate(rows):
                self.draw_row(y + 1 + n, r)
            self.put(H - 1, 1, asc(f"Enter to go ahead {S['dot']} Esc to stop").ljust(W - 2), self.c(4))
            try:
                self.scr.move(y + 2, min(5 + len(buf), W - 2))
            except curses.error:
                pass
            self.scr.refresh()
            k = self.getkey()
            if k == 27:
                self.draw()
                return None
            if k in (10, 13, curses.KEY_ENTER):
                self.draw()
                return buf.strip() or default or None
            if k in (curses.KEY_BACKSPACE, 127, 8):
                buf = buf[:-1]
            elif 32 <= k < 0x110000:
                buf += chr(k)

    def confirm(self, title, lines, level, name=None):
        """level 1: one key. level 2: red box, type the name (or 'yes')."""
        name = name or "yes"
        buf, top = "", 0
        while True:
            H, W = self.scr.getmaxyx()
            self.scr.erase()
            red = level >= 2
            border = (self.c(2) if red else self.c(4)) | curses.A_BOLD
            view = H - 8
            body = [asc(l)[:W - 6] for l in lines]
            shown = body[top:top + view]
            mark = S["ddag"] if red else S["dag"]
            head = (f"{mark} Can't be undone: " if red else f"{mark} ") + title
            rows = self.box(W - 2, head, shown + [""], border, border)
            for n, r in enumerate(rows):
                self.draw_row(n, r)
            y = len(rows) + 1
            if red:
                ask = f'Type {name} and Enter to go ahead. Esc to stop.'
                self.put(y, 1, asc(ask), border)
                self.put(y + 1, 1, "> " + buf, curses.A_BOLD)
                try:
                    self.scr.move(y + 1, 3 + len(buf))
                except curses.error:
                    pass
            else:
                self.put(y, 1, asc("Press y or Enter to go ahead, n or Esc to stop."), border)
            if len(body) > view:
                self.put(H - 1, 1, asc("\u2191\u2193 scroll the preview"), curses.A_DIM)
            self.scr.refresh()
            k = self.getkey()
            if k == curses.KEY_DOWN:
                top = min(top + 1, max(0, len(body) - view))
                continue
            if k == curses.KEY_UP:
                top = max(0, top - 1)
                continue
            if k in (curses.KEY_NPAGE,):
                top = min(top + view, max(0, len(body) - view))
                continue
            if k in (curses.KEY_PPAGE,):
                top = max(0, top - view)
                continue
            if k in (27, curses.KEY_LEFT):
                self.say("Stopped. Nothing was changed.")
                return False
            if not red:
                if k in (ord("y"), ord("Y"), 10, 13, curses.KEY_ENTER):
                    self.draw()
                    return True
                if k in (ord("n"), ord("N")):
                    self.say("Stopped. Nothing was changed.")
                    return False
            else:
                if k in (10, 13, curses.KEY_ENTER):
                    if buf.strip() == name:
                        self.draw()
                        return True
                    self.say("That didn't match, so nothing was run.", bad=True)
                    return False
                if k in (curses.KEY_BACKSPACE, 127, 8):
                    buf = buf[:-1]
                elif 32 <= k < 0x110000:
                    buf += chr(k)

    # ---------- leaving the screen for real programs ----------
    def leave(self):
        self.set_mouse(False)
        curses.def_prog_mode()
        curses.endwin()

    def come_back(self):
        curses.reset_prog_mode()
        self.set_mouse(self.mouse)
        self.scr.clear()
        self.health_cache = None
        self.draw()

    def ensure_root(self, why=""):
        if os.geteuid() == 0:
            return True
        if not system.have("sudo"):
            self.say("This needs admin rights and sudo isn't installed. Log in as root, "
                     "or install sudo.", bad=True)
            return False
        if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
            return True
        self.leave()
        print("\nj++ needs your password for admin rights" + (f" ({why})" if why else "") + ".")
        ok = subprocess.run(["sudo", "-v"]).returncode == 0
        self.come_back()
        if not ok:
            self.say("No admin rights, so nothing was run.", bad=True)
        return ok

    def capture(self, cmd, root=False, input_text=None, timeout=60):
        if root and os.geteuid() != 0:
            if not self.ensure_root(" ".join(cmd)[:60]):
                return 1, "Admin rights weren't given."
            cmd = ["sudo", "-n"] + list(cmd)
        return system.run(list(cmd), timeout=timeout, input_text=input_text)

    def interactive(self, cmd, root=False, wait=True, note=""):
        if root and os.geteuid() != 0:
            if not self.ensure_root(cmd[:60]):
                return 1
            full = ["sudo", "sh", "-c", cmd]
            shown = "sudo " + cmd
        else:
            full = ["sh", "-c", cmd]
            shown = cmd
        self.leave()
        print(f"\n$ {shown}")
        if note:
            print(note)
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            p = subprocess.Popen(full, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            code = p.wait()
        except OSError as e:
            print(e)
            code = 1
        if wait:
            try:
                input("\nPress Enter to go back to j++ ")
            except (EOFError, KeyboardInterrupt):
                pass
        signal.signal(signal.SIGINT, old)
        self.come_back()
        return code

    # ---------- doing things ----------
    def open_item(self, idx):
        scr = self.stack[-1]
        if idx is None or idx >= len(scr.items):
            return
        it = scr.items[idx]
        self.msg = ""
        if it.kind == "status":
            ok, problems, disk, mem = self.health(force=True)
            if ok:
                self.page("Status", f"All good.\n\nDisk {disk}% used.\nMemory {mem}% used.\n"
                                    "No services have failed.")
            else:
                self.open_fixes(problems)
        elif it.kind == "area":
            self.stack.append(self.area_screen(it.data))
        elif it.kind == "sub":
            a, sub = it.data
            self.stack.append(self.sub_screen(a, sub))
        elif it.kind == "more":
            self.stack.append(self.more_screen(scr.crumbs, it.data))
        elif it.kind == "option":
            self.run_option(it.data)
        elif it.kind == "match":
            self.run_action(it.data[0], it.data[1])
        elif it.kind == "fix":
            fn, target = it.data
            self.run_action(fn, target)

    def open_fixes(self, problems):
        items, n = [], 1
        for p in problems:
            if p["kind"] == "service":
                items.append(Item(n, f"Restart {p['name']}", kind="fix", data=("services.restart", p["name"]),
                                  desc=p["text"]))
                items.append(Item(n + 1, f"What's wrong with {p['name']}?", kind="fix",
                                  data=("services.wrong", p["name"])))
                n += 2
            elif p["kind"] == "disk":
                items.append(Item(n, "Show the biggest folders", kind="fix", data=("disks.biggest", "/"),
                                  desc=p["text"]))
                items.append(Item(n + 1, "Clean up old packages", kind="fix", data=("updates.clean", None)))
                n += 2
            elif p["kind"] == "memory":
                items.append(Item(n, "Top by memory", kind="fix", data=("proc.mem", None), desc=p["text"]))
                n += 1
        scr = Screen(["j++", "Fixes"], "The status bar stays red until this is fixed. "
                     "It's also in Upkeep \u203a Alerts.", "list", items[:9])
        self.stack.append(scr)

    def run_option(self, o):
        if o["action"] is None:
            lines = [f"{o['label']} isn't built yet in this test version."]
            if o["hint"]:
                lines += ["", "For now, the Linux command is:", "", "    " + o["hint"],
                          "", "You can type it in j++ and it runs as it is."]
            self.page(o["label"], "\n".join(lines))
            return
        self.run_action(o["action"])

    def run_action(self, action_id, target=None):
        if action_id in match.STUBS:
            self.run_option(match.STUBS[action_id][0])
            return
        fn = actions.ACTIONS.get(action_id)
        if not fn:
            self.say("That isn't built yet in this test version.")
            return
        try:
            fn(self, target)
        except KeyboardInterrupt:
            self.say("Stopped.")
        except Exception as e:  # keep j++ open if one action breaks
            self.say(f"Something went wrong: {e.__class__.__name__}: {e}", bad=True)
        self.health_cache = None

    def go_back(self):
        if len(self.stack) > 1:
            self.stack.pop()
            self.msg = ""
        else:
            self.say("You're on the home screen. Type exit to leave j++.")

    def is_linux(self, line):
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        if not tokens:
            return False
        first = tokens[0]
        strong = bool(STRONG_SHELL.search(line))
        if "=" in first and not first.startswith("="):
            return True
        is_cmd = (shutil.which(first) is not None or first in BUILTINS or
                  first.startswith(("./", "/", "~/")))
        if not is_cmd:
            return strong
        if first in ENGLISH and len(tokens) >= 2 and not strong and \
                not any(t.startswith("-") for t in tokens[1:]):
            results, _ = match.match(line)
            if results and results[0][0] >= 0.6:
                return False
        return True

    def run_linux(self, line):
        line = line.strip()
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        if tokens and tokens[0] == "cd":
            path = os.path.expanduser(tokens[1] if len(tokens) > 1 else "~")
            try:
                os.chdir(path)
                self.say(f"Now in {os.getcwd()}")
            except OSError as e:
                self.say(f"cd: {e.strerror}", bad=True)
            return
        if tokens and tokens[0] in ("j++", "jpp"):
            self.say("You're already in j++.")
            return
        if any(re.search(p, line) for p in DANGER):
            if not self.confirm("This Linux command can't be undone", [
                    "You typed:", "", "    " + line, "",
                    "It deletes or overwrites data, and j++ can't put it back."], 2, "yes"):
                return
        first = os.path.basename(tokens[0]) if tokens else ""
        if first == "sudo" and len(tokens) > 1:
            first = os.path.basename(tokens[1])
        full = first in FULLSCREEN
        self.leave()
        print(f"\n$ {line}")
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            p = subprocess.Popen(["bash", "-c", line],
                                 preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
            code = p.wait()
        except OSError as e:
            print(e)
            code = 1
        if not full:
            try:
                input(f"\n[{'done' if code == 0 else f'exit code {code}'}] Press Enter to go back to j++ ")
            except (EOFError, KeyboardInterrupt):
                pass
        signal.signal(signal.SIGINT, old)
        history.add("Linux command", line)
        self.come_back()
        self.msg, self.msg_bad = (f"Ran: {line}" if code == 0 else f"Ran: {line} (exit code {code})"), code != 0

    def linux_shell(self):
        rc_dir = os.path.expanduser("~/.cache/jpp")
        os.makedirs(rc_dir, exist_ok=True)
        rc = os.path.join(rc_dir, "lshell.rc")
        with open(rc, "w") as f:
            f.write('[ -f ~/.bashrc ] && . ~/.bashrc\n'
                    'export JPP_LMODE=1\n'
                    'j++() { exit 0; }\n'
                    'jpp() { exit 0; }\n'
                    'PS1="(L) ${PS1:-\\u@\\h:\\w\\$ }"\n'
                    'echo "Linux shell. Type exit, press Ctrl+D or type j++ to go back to j++."\n')
        self.leave()
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        subprocess.run(["bash", "--rcfile", rc, "-i"],
                       preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        signal.signal(signal.SIGINT, old)
        self.come_back()
        self.say("Back in j++, where you left off.")

    def show_help(self):
        self.page("Help", asc(
            "How to use j++\n\n"
            "Numbers: press 1 to 9 to open a box or an option.\n"
            "Arrows: \u2191 \u2193 move, \u2192 or Enter opens, \u2190 or Esc goes back.\n"
            "Plain English: type what you need, like \"restart nginx\" or \"what is filling the disk\".\n"
            "  Small typos are fixed. If more than one thing fits, you get a numbered list.\n"
            "  If you write \"not\" or \"don't\", j++ runs nothing.\n"
            "Linux: type any Linux command, like \"ls -la\" or \"sudo systemctl status ssh\".\n"
            "  It runs as it is. Commands that wipe data (rm -r, mkfs, dd to a disk...) ask you to type yes.\n"
            "  You can also type l and then a command, like \"l top\".\n"
            "Linux shell: type capital L and press Enter. Type exit, Ctrl+D or j++ to come back.\n"
            "Words: back, menu (home screen), help, undo, search, exit.\n"
            "Mouse: click selects, double click opens. Type \"mouse off\" if your terminal\n"
            "  (like PuTTY) works better without it, \"mouse on\" to turn it back on.\n"
            "  With the mouse on, hold Shift to select text for copying.\n"
            "Ctrl+C: stops a running command. On the j++ screen it clears what you typed.\n\n"
            "Marks:  \u2020 asks first.  \u2021 can't be undone: you type the name to go ahead.\n"
            "        (soon) means not built yet in this test version; it shows the Linux command.\n\n"
            "Undo: config changes made in j++ (services, sites, settings files, software)\n"
            "  can be undone with \"undo\". Everything is listed in Security \u203a History.\n\n"
            f"j++ version {__version__}. History is in ~/.local/share/jpp/."))

    def search(self, words=None):
        words = words or self.ask("Search every option for:")
        if not words:
            return
        found = []
        wl = words.lower()
        for a in spec.AREAS:
            for s in a["subs"]:
                for o in s["options"] + s["more"]:
                    hay = f"{o['label']} {o['desc']} {s['name']} {a['name']}".lower()
                    score = sum(1 for w in wl.split() if w in hay or match.fix_typo(w)[0] in hay)
                    if score:
                        found.append((score, o, f"{a['name']} \u203a {s['name']}"))
        found.sort(key=lambda r: -r[0])
        if not found:
            self.say(f"Nothing matches {words}.")
            return
        items = []
        for n, (sc, o, where) in enumerate(found[:9]):
            items.append(Item(n + 1, o["label"], kind="option", data=o, mark=mark_for(o["level"]),
                              stub=o["action"] is None, desc=where))
        self.stack.append(Screen(["j++", f"Search: {words}"], "Pick a number.", "list", items))

    def handle_text(self, text):
        line = text.strip()
        self.buf = ""
        self.msg, self.msg_bad = "", False
        if not line:
            return
        if line == "L":
            self.linux_shell()
            return
        low = line.lower()
        if low in ("back",):
            self.go_back()
            return
        if low in ("menu", "home"):
            self.stack = [self.stack[0]]
            self.msg = ""
            return
        if low == "help" or low == "?":
            self.show_help()
            return
        if low in ("status", "fix", "fixes", "alerts", "fix it"):
            for i, it in enumerate(self.stack[0].items):
                if it.kind == "status":
                    self.stack = [self.stack[0]]
                    self.stack[0].sel = i
                    self.open_item(i)
                    return
        if low == "undo":
            self.run_action("history.undo")
            return
        if low == "search" or low.startswith("search "):
            self.search(line[7:].strip() or None)
            return
        if low in ("exit", "quit"):
            raise SystemExit(0)
        if low in ("mouse on", "mouse off"):
            self.mouse = low.endswith("on")
            self.settings["mouse"] = self.mouse
            save_settings(self.settings)
            self.set_mouse(self.mouse)
            self.say(f"Mouse is {'on' if self.mouse else 'off'}. j++ remembers this.")
            return
        if low.isdigit():
            n = int(low)
            scr = self.stack[-1]
            for i, it in enumerate(scr.items):
                if it.num == n:
                    scr.sel = i
                    self.open_item(i)
                    return
            self.say(f"There's no {n} here.", bad=True)
            return
        if low.startswith("l ") and len(line) > 2:
            self.run_linux(line[2:])
            return
        if self.is_linux(line):
            self.run_linux(line)
            return
        if match.has_negation(line):
            self.say("You wrote \"not\", so I didn't run anything. Tell me what you'd like instead.")
            return
        results, fixes = match.match(line)
        note = ""
        if fixes:
            note = "I read " + ", ".join(f'"{a}" as "{b}"' for a, b in fixes) + ". "
        if not results or results[0][0] < 0.15:
            self.say(note + "I didn't find that. Try other words, a number, or type help.", bad=True)
            return
        top = results[0]
        second = results[1][0] if len(results) > 1 else 0
        target = match.extract_target(line, top[1])
        if top[0] >= 0.75 and top[0] - second >= 0.1:
            self.msg = note + f"{top[2]} ({top[3]})"
            self.run_action(top[1], target)
            if note and not self.msg.startswith("I read"):
                self.msg = note + self.msg
            return
        items = []
        for n, (score, aid, label, where) in enumerate(results[:9]):
            items.append(Item(n + 1, label, kind="match", data=(aid, match.extract_target(line, aid)),
                              desc=where))
        self.stack.append(Screen(["j++", f'"{line}"'], note + "Which one did you mean? Pick a number.",
                                 "list", items))

    def click(self, my, mx, double):
        for idx, (r0, r1, x0, x1) in self.regions.items():
            if r0 <= my <= r1 and x0 <= mx - 1 <= x1:
                self.stack[-1].sel = idx
                if double:
                    self.open_item(idx)
                return

    def move(self, d):
        scr = self.stack[-1]
        n = len(scr.items)
        if n:
            scr.sel = (scr.sel + d) % n

    def loop(self):
        while True:
            self.draw()
            try:
                k = self.scr.get_wch()
            except curses.error:
                if time.time() - self.health_time > 20:
                    self.health_cache = None
                continue
            except KeyboardInterrupt:
                self.buf = ""
                self.say("Cleared. Type exit to leave j++.")
                continue
            if isinstance(k, str):
                if k in ("\n", "\r"):
                    if self.buf.strip():
                        self.handle_text(self.buf)
                    else:
                        self.open_item(self.stack[-1].sel)
                elif k == "\x1b":
                    if self.buf:
                        self.buf = ""
                    else:
                        self.go_back()
                elif k in ("\x7f", "\b"):
                    self.buf = self.buf[:-1]
                elif k == "\t":
                    self.move(1)
                elif k == "\x15":  # Ctrl+U clears the line, like in bash
                    self.buf = ""
                elif k == "\x04":  # Ctrl+D
                    pass
                elif k.isdigit() and not self.buf and k != "0":
                    self.handle_text(k)
                elif k.isprintable():
                    self.buf += k
                continue
            if k == curses.KEY_RESIZE:
                continue
            if k in (curses.KEY_BACKSPACE,):
                self.buf = self.buf[:-1]
            elif k == curses.KEY_DOWN:
                self.move(1)
            elif k == curses.KEY_UP:
                self.move(-1)
            elif k == curses.KEY_RIGHT or k == curses.KEY_ENTER:
                if self.buf.strip() and k == curses.KEY_ENTER:
                    self.handle_text(self.buf)
                elif not self.buf:
                    self.open_item(self.stack[-1].sel)
            elif k == curses.KEY_LEFT:
                if not self.buf:
                    self.go_back()
                else:
                    self.buf = self.buf[:-1]
            elif k == curses.KEY_NPAGE:
                self.stack[-1].scroll += 10
            elif k == curses.KEY_PPAGE:
                self.stack[-1].scroll = max(0, self.stack[-1].scroll - 10)
            elif k == curses.KEY_HOME:
                self.stack = [self.stack[0]]
            elif k == curses.KEY_F1:
                self.show_help()
            elif k == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, b = curses.getmouse()
                except curses.error:
                    continue
                if b & getattr(curses, "BUTTON4_PRESSED", 0):
                    self.stack[-1].scroll = max(0, self.stack[-1].scroll - 3)
                elif b & getattr(curses, "BUTTON5_PRESSED", 0):
                    self.stack[-1].scroll += 3
                elif b & curses.BUTTON1_DOUBLE_CLICKED:
                    self.click(my, mx, True)
                elif b & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED):
                    self.click(my, mx, False)


def check():
    ok, problems, disk, mem = system.health()
    if ok:
        print(f"{S['ok']} All good {S['dot']} Disk {disk}% {S['dot']} Memory {mem}%")
    else:
        print(f"{S['bad']} " + "; ".join(p["text"] for p in problems) +
              f" {S['dot']} Disk {disk}% {S['dot']} Memory {mem}%")
    return 0 if ok else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V"):
        print(f"j++ {__version__}")
        return 0
    if argv and argv[0] in ("--help", "-h"):
        print("j++: a plain-English home screen for your Debian server.\n\n"
              "  j++            open j++\n  j++ --check    print the status bar and exit\n"
              "  j++ --version  show the version\n\nInside j++, type help.")
        return 0
    if argv and argv[0] == "--check":
        return check()
    if os.environ.get("JPP_RUNNING"):
        print("j++ is already open. Type exit to go back to it.")
        return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("j++ needs a terminal. Try j++ --check for a one-line status.")
        return 1
    os.environ.setdefault("ESCDELAY", "25")

    def run(scr):
        app = App(scr)
        try:
            app.loop()
        except SystemExit:
            pass
    curses.wrapper(run)
    print("Bye from j++. Type j++ to open it again.")
    return 0
