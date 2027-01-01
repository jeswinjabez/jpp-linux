"""Live view: what uses the processor, the memory, the disks and the network right now, and which programs do that.

The numbers come from /proc, once a second. The right mouse button on a program can end it, restart its service, lower its
priority and open its logs. Nothing here stops anything without asking.
"""
import collections
import os
import pwd
import re
import time

from . import history, menus, system
from .homeboxes import Box, Sketch, hot, percent_of
from .menus import Entry, menu
from .network import unit_of
from .pulse import short_time, speed
from .steps import ACTIONS, action, look
from .theme import S
from .things import Thing
from .ui import WORDS, Here, shorten

TITLE = "Live view"
FAR = 10 ** 6
EVERY = 1.0                     # seconds between two looks
KEEP = 240                      # looks that the pictures remember
SORTS = {"cpu": "CPU", "memory": "memory", "disk": "disk"}                 # the ones with a button
MORE_SORTS = {"name": "name", "who": "owner", "old": "running time", "unit": "service"}      # the title of every column sorts
WORDS_FOR = {"processor": "cpu", "ram": "memory", "program": "name", "owner": "who", "user": "who", "person": "who", "time": "old", "running": "old", "running time": "old", "service": "unit"}
CARDS = re.compile(r"(lo|docker|br-|veth|virbr|vnet|lxc|cni|flannel|cali|podman|wg|tun|tap)")        # network cards that aren't real ones


class Program:
    """One running program. cpu: percent of the whole server. mem: bytes. disk: bytes per second, None when only an admin may know."""

    def __init__(self, pid, start, who, uid, name, command, unit):
        self.pid, self.start, self.who, self.uid, self.name, self.command, self.unit, self.short = pid, start, who, uid, name, command, unit, name
        self.cpu, self.mem, self.disk, self.ticks, self.bytes, self.old = 0.0, 0, None, 0, None, 0


def _text(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def read_stat(text):
    """(name, ticks used, start, pages in memory) out of /proc/PID/stat, or None."""
    try:
        rest = text[text.rindex(")") + 1:].split()
        return text[text.index("(") + 1:text.rindex(")")], int(rest[11]) + int(rest[12]), int(rest[19]), int(rest[21])
    except (ValueError, IndexError):
        return None


class Meter:
    """Measures the server and its programs."""

    def __init__(self):
        self.programs, self.all, self.at = {}, None, 0
        self.cores, self.load, self.total, self.used, self.up = os.cpu_count() or 1, 0.0, 0, 0, 0
        self.reading = self.writing = self.coming = self.going = None
        self.cpus, self.mems, self.disks, self.nets = (collections.deque(maxlen=KEEP) for _ in range(4))
        self._disk = self._net = None

    @property
    def cpu(self):
        return self.cpus[-1] if self.cpus else None

    @property
    def mem(self):
        return self.mems[-1] if self.mems else None

    def look(self):
        now = time.monotonic()
        took = max(0.05, now - self.at) if self.at else None
        self.at = now
        n = [int(x) for x in _text("/proc/stat").split("\n", 1)[0].split()[1:9]] or [0] * 8
        total, idle = sum(n), n[3] + n[4]
        spent = total - self.all[0] if self.all else 0
        if spent > 0:
            self.cpus.append(max(0, min(100, round(100 * (1 - (idle - self.all[1]) / spent)))))
        self.all = total, idle
        memory = dict(re.findall(r"(?m)^(\w+):\s+(\d+)", _text("/proc/meminfo")))
        self.total = int(memory.get("MemTotal", 0)) * 1024
        self.used = self.total - int(memory.get("MemAvailable", 0)) * 1024
        if self.total:
            self.mems.append(round(100 * self.used / self.total))
        self.load = float((_text("/proc/loadavg").split() or ["0"])[0])
        self.up = float((_text("/proc/uptime").split() or ["0"])[0])
        self.reading, self.writing, self._disk = self.flow(self.disk_bytes(), self._disk, took, self.disks)
        self.coming, self.going, self._net = self.flow(self.net_bytes(), self._net, took, self.nets)
        self.look_at_programs(spent, took)

    @staticmethod
    def flow(now, before, took, kept):
        """Bytes per second out of two looks: (one way, the other way, what to remember)."""
        if before is None or not took:
            return None, None, now
        a, b = (max(0, x - y) / took for x, y in zip(now, before))
        kept.append(a + b)
        return a, b, now

    @staticmethod
    def disk_bytes():
        read = written = 0
        for ln in _text("/proc/diskstats").splitlines():
            f = ln.split()
            if len(f) > 9 and not re.match(r"(loop|ram|zram|dm-|md|sr|fd)", f[2]) and os.path.exists(f"/sys/block/{f[2]}"):
                read, written = read + int(f[5]) * 512, written + int(f[9]) * 512
        return read, written

    @staticmethod
    def net_bytes():
        came = went = 0
        for ln in _text("/proc/net/dev").splitlines()[2:]:
            card, _, rest = ln.strip().partition(":")
            n = rest.split()
            if len(n) >= 9 and not CARDS.match(card):
                came, went = came + int(n[0]), went + int(n[8])
        return came, went

    def look_at_programs(self, spent, took):
        page, hz, found = os.sysconf("SC_PAGE_SIZE"), os.sysconf("SC_CLK_TCK"), {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            stat = read_stat(_text(f"/proc/{pid}/stat"))
            if not stat or not stat[3]:                         # it ended just now, or it is a part of Linux itself
                continue
            name, ticks, start, pages = stat
            p = self.programs.get(int(pid))
            if p is None or p.start != start or p.short != name:
                p = self.meet(int(pid), start, name)
                if p is None:
                    continue
                p.ticks = ticks
            p.cpu = min(100.0, 100 * max(0, ticks - p.ticks) / spent) if spent > 0 else p.cpu
            p.ticks, p.mem, p.old = ticks, pages * page, max(0, self.up - start / hz)
            io = dict(re.findall(r"(?m)^(read_bytes|write_bytes): (\d+)", _text(f"/proc/{pid}/io")))
            total = sum(map(int, io.values())) if io else None
            p.disk = max(0, total - p.bytes) / took if took and total is not None and p.bytes is not None else 0 if total is not None else None
            p.bytes = total
            found[int(pid)] = p
        self.programs = found

    @staticmethod
    def meet(pid, start, short):
        """What doesn't change about a program is only looked up once."""
        try:
            uid = os.stat(f"/proc/{pid}").st_uid
        except OSError:
            return None
        try:
            who = pwd.getpwuid(uid).pw_name
        except KeyError:
            who = str(uid)
        words = _text(f"/proc/{pid}/cmdline").split("\0")
        first = os.path.basename(words[0].split(" ")[0]).rstrip(":")
        unit = unit_of(pid) or ""
        p = Program(pid, start, who, uid, first if len(short) == 15 and first.startswith(short) else short, " ".join(words).strip() or short, "" if unit.startswith(("user@", "session")) else unit)
        p.short = short
        return p


def amount(n):
    return "-" if n is None else speed(n) if n >= 500 else "0"


def percent(n):
    return f"{n:.0f}%" if n >= 10 else f"{n:.1f}%" if n >= 0.05 else "0%"


def bar(ui, wide, share, tone, bg):
    """A row of dots, on from the left. A little is never nothing."""
    on = 0 if share < 0.5 else max(1, min(wide, round(wide * share / 100)))
    return [(S["full_dot"] * on, ui.at("red" if hot(share) else tone, bg)), (S["empty"] * (wide - on), ui.at("faint" if bg == "lift" else "track", bg))]


# ---------- the boxes at the top ----------

def picture(b, row, high, numbers, top, red=False):
    """The last looks as columns of dots, the newest ones orange. top: what reaches the upper edge."""
    many, floor = b.wide, high * 4 - 1
    s = Sketch(b, row, b.pad, many, high)
    numbers = ([None] * many + list(numbers))[-many:]
    for i, n in enumerate(numbers):
        dots = max(1, round((floor + 1) / 2 * min(1, n / top))) if n else 1
        for y in range(dots):
            s.dot(i * 2, floor - 2 * y, "track" if not n else "red" if red and hot(n) else "orange" if i >= many - 3 else "white")
    s.done()


def boxes(ui, m, w, high):
    """CPU, memory, disk and network next to each other, as rows."""
    wide = [(w - 3) // 4 + (n < (w - 3) % 4) for n in range(4)]
    found = []
    for n, name in enumerate(("CPU", "MEMORY", "DISK", "NETWORK")):
        b = Box(ui, wide[n], high)
        b.pad = 2 if wide[-1] >= 22 else 1                              # the same in all four
        b.wide = b.w - 2 * b.pad
        left, end = b.pad, b.w - b.pad
        b.put(1, left, name, "white", True)
        rows = high - 5                                                 # for the picture
        if n < 2:
            value, kept = (m.cpu, m.cpus) if not n else (m.mem, m.mems)
            says = percent_of(None if value is None else round(value))
            b.put(1, end - len(says), says, "red" if hot(value) else "orange", True)
            on = max(1, round(b.wide * value / 100)) if value else 0
            b.put(high - 3, left, S["full_dot"] * on, "red" if hot(value) else "orange")
            b.put(high - 3, left + on, S["empty"] * (b.wide - on), "track")
            size = system.gigabytes
            ways = (f"{m.cores} core{'s' * (m.cores != 1)}   load {m.load:.1f}", f"{m.cores} core{'s' * (m.cores != 1)}") if not n else (f"{size(m.used)} of {size(m.total)} used", f"{size(m.used)} of {size(m.total)}", size(m.used))
            b.put(high - 2, left, next((t for t in ways if len(t) <= b.wide), ""), "faint")
            top = 100
        else:
            kept, pair = (m.disks, (("READ", m.reading, "white"), ("WRITE", m.writing, "orange"))) if n == 2 else (m.nets, (("IN", m.coming, "white"), ("OUT", m.going, "orange")))
            for i, (word, value, tone) in enumerate(pair):
                b.put(high - 3 + i, left, word, "faint")
                b.put(high - 3 + i, left + 6, speed(value or 0)[:b.wide - 6], tone, True)
            top = max([1e5, *kept])
        if rows > 0:
            picture(b, 2, rows, kept, top, n < 2)
        found.append(b.rows())
    gap = [(" ", 0)]
    return [found[0][y] + gap + found[1][y] + gap + found[2][y] + gap + found[3][y] for y in range(high)]


def lines(ui, m, w):
    """The same in two rows, for a small window. In a very small one the disk and the network have a row each."""
    half, rows = (w - 2) // 2, []
    disk, net = ("DISK", m.reading, m.writing), ("NETWORK", m.coming, m.going)
    for pair in ((("CPU", m.cpu), ("MEMORY", m.mem)), *(((disk, net),) if w >= 68 else ((disk,), (net,)))):
        row = []
        for n, (name, *v) in enumerate(pair):
            part = [(f"{name:<8}", ui.at("faint"))]
            if len(v) == 1:
                says = percent_of(v[0]).rjust(5)
                part += [*bar(ui, half - 14, v[0] or 0, "orange", "base"), (says, ui.at("red" if hot(v[0]) else "white", bold=True))]
            else:
                a, b = (speed(x or 0) for x in v)
                part += [(S["down"] + " " + a, ui.at("white")), ("  " + S["up"] + " " + b, ui.at("orange"))]
            took = sum(len(t) for t, _ in part)
            row += part + [(" " * ((half if len(pair) > 1 else w - 2) - took + 2 * (not n)), 0)]
        rows.append(row)
    return rows


# ---------- the list ----------

def columns(w):
    """[(key, title, width)] of what fits in a list this wide. The name takes what is left."""
    if w >= 104:
        return [("name", "PROGRAM", 0), ("cpubar", "CPU", 10), ("cpu", "", 5), ("membar", "MEMORY", 10), ("mem", "", 7), ("disk", "DISK", 9), ("who", "OWNER", 11), ("old", "RUNNING", 7), ("unit", "SERVICE", 18)]
    if w >= 84:
        return [("name", "PROGRAM", 0), ("cpubar", "CPU", 8), ("cpu", "", 5), ("mem", "MEMORY", 7), ("disk", "DISK", 9), ("who", "OWNER", 10), ("old", "RUNNING", 7), ("unit", "SERVICE", 12)]
    if w >= 68:
        return [("name", "PROGRAM", 0), ("cpubar", "CPU", 6), ("cpu", "", 5), ("mem", "MEMORY", 7), ("disk", "DISK", 9), ("who", "OWNER", 9), ("old", "RUNNING", 7)]
    return [("name", "PROGRAM", 0), ("cpu", "CPU", 5), ("mem", "MEMORY", 7), ("who", "OWNER", 8), ("old", "RUNNING", 7)]


SORT_OF = {"cpubar": "cpu", "membar": "memory", "mem": "memory"}            # the other ones have the name of their column
RIGHT = {"cpu", "mem", "disk", "old"}           # numbers stand at the right of their column


class Window:
    def __init__(self, ui):
        self.ui, self.meter, self.sort, self.turned, self.held, self.buf = ui, Meter(), "cpu", False, False, ""        # turned: the other way round
        self.sel, self.top, self.wish = None, 0, []             # the chosen program (pid, start), the first line that is shown
        self.shown, self.view, self.first, self.heads = [], 1, 0, []

    # ---------- what to show ----------
    def programs(self):
        """Sorted, and only what fits the typed text."""
        words, m = self.buf.lower().strip(), self.meter
        found = [p for p in m.programs.values() if not words or any(words in t.lower() for t in (p.name, p.who, p.unit)) or words == str(p.pid)]
        turn = -1 if self.turned else 1
        numbers = {"cpu": lambda p: (-turn * round(p.cpu, 1), -turn * p.mem), "memory": lambda p: -turn * p.mem, "disk": lambda p: (p.disk is None, -turn * (p.disk or 0), -p.cpu, -p.mem), "old": lambda p: -turn * p.old}
        if self.sort in numbers:
            return sorted(found, key=lambda p: (numbers[self.sort](p), p.pid))
        # Words from A to Z. What has none, like a program without a service, stands at the end both ways.
        found.sort(key=lambda p: (p.name.lower(), p.pid))
        found.sort(key=lambda p: getattr(p, self.sort).lower(), reverse=self.turned)
        return sorted(found, key=lambda p: not getattr(p, self.sort))

    def where(self):
        return next((n for n, p in enumerate(self.shown) if (p.pid, p.start) == self.sel), None)

    def line(self, p, cols, w, on):
        """One program as a row."""
        ui, bg, m = self.ui, "lift" if on else "base", self.meter
        row, at = [], ui.at
        for n, (key, _, wide) in enumerate(cols):
            if n:
                row.append((" " * (1 if key in ("cpu", "mem") and cols[n - 1][0].endswith("bar") else 2), at("text", bg)))
            share = p.cpu if key.startswith("cpu") else 100 * p.mem / m.total if m.total else 0
            if key == "cpubar":
                row += bar(ui, wide, p.cpu, "orange", bg)
            elif key == "membar":
                row += bar(ui, wide, share, "white", bg)
            else:
                text = {"name": p.name, "cpu": percent(p.cpu), "mem": system.gigabytes(p.mem), "disk": amount(p.disk), "who": p.who, "old": short_time(p.old), "unit": p.unit or "-"}[key]
                tone = "red" if key in ("cpu", "mem") and hot(share) else "white" if key == "name" or SORT_OF.get(key, key) == self.sort or key == "disk" and p.disk else "faint" if text in ("-", "0", "0%") else "soft"
                wide = wide or w
                text = shorten(text, wide)
                row.append((text.rjust(wide) if key in RIGHT else text.ljust(wide), at(tone, bg, key == "name")))
        return row

    def body(self, w, view):
        """The whole screen between the buttons and the input box, exactly view rows."""
        ui, m = self.ui, self.meter
        high = 9 if view >= 28 else 7 if view >= 21 else 6 if view >= 17 and w >= 90 else 0
        rows = boxes(ui, m, w, high) if high else lines(ui, m, w) if view >= 9 else []
        self.shown = self.programs()
        room = self.view = max(1, view - len(rows) - 3)
        self.top = max(0, min(self.top, len(self.shown) - room))
        cols, inner = columns(w), w - 4
        gaps = sum(1 if c[0] in ("cpu", "mem") and cols[n][0].endswith("bar") else 2 for n, c in enumerate(cols[1:]))
        name = inner - gaps - sum(c[2] for c in cols)
        line, chosen = ui.at("line"), self.where()
        rows.append([(S["tl"] + S["h"] * (w - 2) + S["tr"], line)])
        head, x, self.heads = [], 2, []
        for n, (key, title, wide) in enumerate(cols):
            gap = 0 if not n else 1 if key in ("cpu", "mem") and cols[n - 1][0].endswith("bar") else 2
            wide = wide or name
            sort = SORT_OF.get(key, key)
            on = sort == self.sort and title
            arrow = S["above"] if self.turned else S["below"]
            text = title if not on else f"{title} {arrow}" if len(title) + 2 <= wide else title[:wide - 1] + arrow
            head += [(" " * gap, 0), (text.rjust(wide) if key in RIGHT else text.ljust(wide), ui.at("orange" if on else "faint", bold=bool(on)))]
            self.heads.append((x if n else 0, x + gap + wide, sort))       # with the gap before it, so there is no place between two columns
            x += gap + wide
        side = [(S["v"] + " ", line)]
        rows.append(side + head + [(" " + S["v"], line)])
        self.first = len(rows)
        whole = len(self.shown)
        size = max(1, room * room // max(1, whole))
        at = round(self.top * (room - size) / (whole - room)) if whole > room else 0
        for n in range(room):
            if self.top + n < whole:
                row = self.line(self.shown[self.top + n], cols, name, self.top + n == chosen)
            else:
                says = "No program has that in its name." if self.buf.strip() and not whole and not n else ""
                row = [(says.ljust(inner), ui.at("faint"))]
            thumb = whole > room and at <= n < at + size
            rows.append(side + row + [(" ", 0), (S["full"] if thumb else S["v"], ui.at("faint") if thumb else line)])
        rows.append([(S["bl"] + S["h"] * (w - 2) + S["br"], line)])
        return rows

    def draw(self):
        ui, m = self.ui, self.meter
        crumbs = ui._crumbs(TITLE)
        busy = sum(p.cpu >= 0.05 for p in m.programs.values())
        says = f"{system.many(len(m.programs), 'program')}, {busy} busy right now"
        if self.sort == "disk" and os.geteuid() != 0:
            says += ". Only an admin sees the disk use of other people's programs"
        status = [(says + (". Held: the numbers stand still" if self.held else ""), "plain")]
        tools = [(f"{S['back']} Back", "esc", True)] + [(f"By {name}", f"by-{key}", key == self.sort) for key, name in SORTS.items()] + [("Go on" if self.held else "Hold", "hold", self.held)]
        keys = [("\u2191\u2193", "choose"), ("\u2190\u2192", "sort"), ("Enter", "details"), ("Esc", "back")]
        kept = []

        def body(w, view):
            kept[:] = self.body(w, view)
            return kept, None
        _, top, _ = ui.frame(crumbs, body, "", status, buf=self.buf, keys=keys, tools=tools)
        ui.backdrop = crumbs, kept, status, None, {"keys": keys, "tools": tools}
        return top

    # ---------- one round after the other ----------
    def run(self):
        ui = self.ui
        behind = ui.backdrop
        self.meter.look()
        self.meter.cpus.extend(ui.live.pulse.here.cpus)         # what the home screen measured already
        time.sleep(0.25)
        self.meter.look()
        try:
            while True:
                if not self.held and time.monotonic() - self.meter.at >= EVERY * 0.9:
                    self.meter.look()
                top = self.draw()
                k, y, what = ui._mouse_key(ui.getkey())
                if k not in (None, "", "resize"):
                    if (self.mouse(y - top, ui.pointer[1] - ui.left, what) if k == "mouse" else self.press(k)):
                        return
                while ui.pending:
                    text = str(ui.pending).strip()
                    if isinstance(ui.pending, Here) or text.lower() in ("menu", "home", "exit", "quit"):
                        return
                    ui.pending = None
                    self.do(ui.handle_text, text)
        finally:
            ui.backdrop = behind

    def do(self, fn, *args):
        """Run a job of j++ here, and look again."""
        ui = self.ui
        before, deep = ui.stack, len(ui.stack)
        ui.safely(lambda: fn(*args))
        if not ui.pending and (ui.stack is not before or len(before) > deep):
            ui.pending = Here()
        self.meter.look()

    def order(self, sort):
        """The same one again turns it round."""
        self.turned = sort == self.sort and not self.turned
        self.sort, self.top = sort, 0

    def move(self, by):
        if not self.shown:
            return
        at, last = self.where(), len(self.shown) - 1
        if abs(by) == FAR:
            n = 0 if by < 0 else last
        elif at is None:
            n = 0 if by > 0 else None                           # the first key only shows where they are
        else:
            n = None if at == 0 and by < 0 else max(0, min(last, at + by))
        if n is None:
            self.ui.look_up()
            return
        self.sel = self.shown[n].pid, self.shown[n].start
        self.top = min(max(self.top, n - self.view + 1), n)

    def press(self, k):
        """One key. True: close."""
        ui = self.ui
        if k.startswith("by-"):
            self.order(k[3:])
        elif k == "hold":
            self.held = not self.held
        elif k in ("esc", "^c") and not ui.leaves(self.buf):
            self.buf = ""
        elif k in ("esc", "^c", "place"):
            return True
        elif k in ("up", "down", "pgup", "pgdn", "home", "end"):
            self.move({"up": -1, "down": 1, "pgup": -self.view, "pgdn": self.view, "home": -FAR, "end": FAR}[k])
        elif k in ("left", "right") and not self.buf:
            names = list(dict.fromkeys(sort for _, _, sort in self.heads)) or list(SORTS)
            at = names.index(self.sort) if self.sort in names else 0
            self.order(names[(at + (1 if k == "right" else -1)) % len(names)])
        elif k == "enter" and self.buf.strip():
            return self.typed(self.buf.strip())
        elif k == "enter":
            self.open(self.where())
        elif len(k) == 1 or k in ("backspace", "left", "right"):
            ui.msg, ui.details = "", None
            self.buf = ui.after_key(k, self.buf)
        return False

    def typed(self, text):
        """Enter after something was typed: a word to sort by, a part of a name, or a sentence."""
        words = text.lower()
        sort = re.fullmatch(rf"(?:sort |order )?(?:by )?({'|'.join([*SORTS, 'name', *WORDS_FOR])})", words)
        if words in ("back", "menu", "home", "exit", "quit"):
            self.buf = ""
            self.ui.pending = None if words == "back" else text
            return True
        if sort and (not self.shown or " " in words):
            self.buf = ""
            self.order(WORDS_FOR.get(sort[1], sort[1]))
        elif self.shown and words not in WORDS:
            self.sel, self.top = (self.shown[0].pid, self.shown[0].start), 0
        else:
            self.buf = ""
            self.do(self.ui.handle_text, text)
        return False

    def open(self, n):
        if n is not None:
            self.do(ACTIONS["proc.about"], self.ui, str(self.shown[n].pid))

    def mouse(self, row, col, what):
        if what in ("up", "down"):
            self.top = max(0, min(self.top + (3 if what == "down" else -3), len(self.shown) - self.view))
            return False
        n = self.top + row - self.first
        on = n if 0 <= row - self.first < self.view and n < len(self.shown) else None
        if what == "click" and row == self.first - 1:
            sort = next((s for a, b, s in self.heads if a <= col < b), None)
            if sort:
                self.order(sort)
        elif what == "double" and self.where() is not None:             # the list may have moved since the first click
            self.open(self.where())
        elif what in ("click", "right", "ctrl"):
            self.sel = (self.shown[on].pid, self.shown[on].start) if on is not None else None
            if what != "click":
                self.menu(self.shown[on] if on is not None else None)
        return False

    def menu(self, p):
        """The right mouse button."""
        self.draw()
        self.wish = []
        thing = Thing("running", str(p.pid), title=f"{p.name} (number {p.pid})", program=p, unit=p.unit, wish=self.wish) if p else Thing("live", TITLE, wish=self.wish, held=self.held)
        self.do(self.ui.context, thing)
        for w in self.wish:
            self.order(w) if w in SORTS or w in MORE_SORTS else self.press(w) if w == "hold" else None


# ---------- what can be done with a program ----------

@menu("running", "Keep it running", TITLE, opens="proc.about")
def task(ui, t):
    p = t.program
    return [Entry("End task", lambda ui: end(ui, p), mark=1), Entry(f"Restart the service, {p.unit}"[:40], lambda ui: restart(ui, p.unit), mark=1) if p.unit else None,
            Entry("Lower the priority", "proc.nice", str(p.pid), mark=1), Entry("Open logs", lambda ui: logs(ui, p)), Entry("Details", "proc.about", str(p.pid)), Entry("Refresh", lambda ui: None)]


@menu("live", "Keep it running", TITLE)
def live(ui, t):
    return [Entry("Refresh", lambda ui: None), *(Entry(f"Sort by {name}", lambda ui, key=key: t.wish.append(key)) for key, name in {**SORTS, **MORE_SORTS}.items()), Entry("Go on" if t.held else "Hold", lambda ui: t.wish.append("hold"))]


def parents():
    """The programs that this j++ runs in: its shell, the login, and so on up to the first one."""
    found, pid = [], os.getpid()
    while pid > 1 and pid not in found:
        found.append(pid)
        text = _text(f"/proc/{pid}/stat")
        pid = int(text[text.rindex(")") + 1:].split()[1]) if ")" in text else 0
    return found


def there(p):
    """Does this very program still run? Its number may belong to another one by now."""
    stat = read_stat(_text(f"/proc/{p.pid}/stat"))
    return bool(stat) and stat[2] == p.start and " Z " not in _text(f"/proc/{p.pid}/stat").rsplit(")", 1)[-1][:4]


def gone(p, patience):
    end = time.monotonic() + patience
    while there(p):
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def end(ui, p):
    """End task: ask the program to close, and force it when it doesn't within three seconds."""
    if p.pid == 1:
        ui.say("That is the program that runs the whole server. To restart or shut down the server, type: restart the server", bad=True)
        return
    if p.pid in parents():
        ui.say("j++ itself runs in that program. To close j++, press Q on the home screen.", bad=True)
        return
    if p.unit and ui.blocked(["systemctl", "stop", p.unit]):
        return
    if not ui.may_change(f"end {p.name}"):
        return
    typed = ui.ask(f"End {p.name}? What isn't saved in it is lost. Type part of its name to go ahead:")
    if not typed:
        ui.say("Stopped. Nothing was changed.")
        return
    if typed.lower() not in p.name.lower():
        ui.say(f"{typed} isn't part of the name {p.name}, so nothing was ended.", bad=True)
        return
    if not there(p):
        ui.say(f"{p.name} has ended already.")
        return
    root, how = p.uid != os.geteuid(), "TERM"
    ui.say(f"Ending {p.name}{S['dots']}")
    code, out = ui.capture(["kill", "-TERM", str(p.pid)], root=root)
    if code == 0 and not gone(p, 3):
        how = "KILL"
        code, out = ui.capture(["kill", "-KILL", str(p.pid)], root=root)
        gone(p, 2)
    if there(p):
        ui.fail(f"{p.name} didn't end", out or "Linux gave no reason. It may wait for a disk or a network folder that doesn't answer.", f"kill -{how} {p.pid}")
        return
    history.add(f"Ended {p.name} (number {p.pid})", ("sudo " if root else "") + f"kill -{how} {p.pid}", root=root)
    ui.changed = True
    again = f" The service {p.unit} started it again. To stop it, type: stop {p.unit}" if p.unit and back(p.unit) else ""
    ui.say(f"{p.name} was ended" + (", by force" if how == "KILL" else "") + "." + again)


def back(unit):
    """Does its service run, or does it start again by itself?"""
    return system.is_active(unit) in ("active", "activating", "reloading")


def restart(ui, unit):
    if ui.confirm(f"Restart {unit}?", ["For a moment nobody can use it.", f"This runs: sudo systemctl restart {unit}"], 1):
        ACTIONS["services.restart"](ui, unit)


def logs(ui, p):
    """The logs of its service, or what the program itself wrote to the log of the server."""
    if p.unit:
        ui.run_action("services.logs", p.unit)
        return
    from .upkeep import clean_log
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-n", "500", f"_COMM={p.short}", root=True)
    if clean_log(out).strip():
        ui.page(f"Log of {p.name} (newest last)", clean_log(out).strip())
    else:
        ui.say(f"{p.name} wrote nothing to the log of the server.")


@action("proc.top")
def top(ui, target=None, **said):
    window = Window(ui)
    if target in SORTS and target != window.sort:
        window.order(target)
    window.run()
