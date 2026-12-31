"""The eight boxes of the home screen: a picture made of dots on top, and the numbers under it.

Everything is made to the size of the box. Every line that a box draws goes through fit(), so nothing ever stands
outside of its box, however small the window is. What a click on something in a box does is told in spots.
"""
import math

from . import favorites, pulse, system
from .dots import Dots, bar, line, ring, text_bar
from .theme import S, asc

# The names on the boxes, the longest one that fits is used.
SHORT = {"Keep it running": ["KEEP IT RUNNING", "RUNNING"], "People and access": ["PEOPLE & ACCESS", "PEOPLE"], "Apps and websites": ["APPS & WEBSITES", "APPS & WEB", "APPS"],
         "Files and storage": ["FILES & STORAGE", "FILES"], "Network": ["NETWORK"], "Security": ["SECURITY"], "Machines": ["MACHINES"], "Favorites": ["FAVORITES"]}


class Box:
    """One box while it is drawn. w, h: the room inside. rows: what stands in it. spots: [(row, from, to, what a click does)]"""

    def __init__(self, ui, w, h):
        self.ui, self.w, self.h, self.rows, self.spots = ui, w, h, [], []
        self.m = ui.live.pulse.viewed

    def at(self, tone="text", bold=False):
        return self.ui.at(tone, "panel", bold)

    def fit(self, row):
        """The row, cut or filled up to exactly the width of the box."""
        out, room = [], self.w
        for text, attr in row:
            text = text[:room]
            if text:
                out.append((text, attr))
                room -= len(text)
        return out + ([(" " * room, self.at())] if room else [])

    def add(self, *rows):
        for row in rows:
            if len(self.rows) < self.h:
                self.rows.append(self.fit(row))

    def draw(self, dots):
        self.add(*dots.lines(lambda tone: self.at(tone or "text")))

    def done(self):
        while len(self.rows) < self.h:
            self.rows.append(self.fit([]))
        return self.rows, self.spots

    # ---------- the numbers under the picture ----------
    def stats_high(self, n):
        """How many rows n numbers take here."""
        return 2 if self.big else min(n, 3 if self.h >= 6 else 2 if self.h >= 4 else 1, self.h)

    @property
    def big(self):
        """Room for numbers next to each other?"""
        return self.h >= 9 and self.w >= 23

    def stats(self, found, last=True):
        """[(name, value, tone, what a click does)]. In a big box they stand next to each other, the value under its name;
        in a small one there is one on each line."""
        found = [(*f, None)[:4] for f in found if f and f[1] is not None]
        if not found:
            return
        wide = [max(len(name), len(str(value))) for name, value, _, _ in found]
        spare = self.w - sum(wide)
        if self.big and spare >= len(found) - 1:
            gap = spare // max(1, len(found) - 1) if len(found) > 2 else min(spare, max(2, self.w // 2 - wide[0]))
            starts = [sum(wide[:n]) + gap * n for n in range(len(found))]
            if last:
                while len(self.rows) < self.h - 2:
                    self.add([])
            names, values = [], []
            for n, (name, value, tone, does) in enumerate(found):
                names.append((name.ljust(wide[n] + gap), self.at("faint")))
                values.append((str(value).ljust(wide[n] + gap), self.at(tone, True)))
                if does:
                    self.spots += [(len(self.rows) + down, starts[n], starts[n] + wide[n], does) for down in (0, 1)]
            self.add(names, values)
            return
        rows = found[:self.stats_high(len(found))]
        if last:
            while len(self.rows) < self.h - len(rows):
                self.add([])
        for name, value, tone, does in rows:
            value = str(value)[:self.w]
            name = name[:max(0, self.w - len(value) - 1)]
            if does:
                self.spots.append((len(self.rows), 0, self.w, does))
            self.add([(name, self.at("faint")), (" " * (self.w - len(name) - len(value)), self.at()), (value, self.at(tone, True))])


def busy(percent):
    return "red" if (percent or 0) > system.BUSY else "orange"


def percent(n):
    return "-" if n is None else f"{n}%"


# ---------- 1 ----------

def running(b):
    m = b.m
    found = [("DISK", percent(m.disks[0][1]) if m.disks else "-", "red" if m.disks and m.disks[0][1] > system.BUSY else "white"),
             ("UP", pulse.short_time(m.up) if m.up is not None else "-", "white"),
             ("LOGS", S["sep"], "orange", ("open", "go:Keep it running/Logs"))]
    room = b.h - b.stats_high(3) - (1 if b.h >= 9 else 0)
    each = b.w // 2
    fine = Dots(1, 1).fine
    high = min(room if room < 8 else room - 3, each // 2 if fine else (each + 1) // 2, 7)       # rows of a ring that is as wide as it is high
    if high >= (3 if fine else 5) and each >= 8:
        d = Dots(b.w, high)
        r = min(each * (2 if fine else 1), d.h) // 2 - 1
        for n, (name, value) in enumerate((("CPU", m.cpu), ("MEM", m.mem))):
            left = each * n + each // 2
            ring(d, left * (2 if fine else 1), d.h // 2, r, value, busy(value), 2 if r >= 9 else 1)
            text = percent(value)
            middle = high // 2 - (1 if high >= 5 else 0)
            d.write(left - len(text) // 2, middle, text, "red" if busy(value) == "red" else "white")
            if high >= 5:
                d.write(left - 1, middle + 1, name, "faint")
        b.draw(d)
        if high < 5:
            b.add([("CPU".center(each), b.at("faint")), ("MEM".center(each), b.at("faint"))])
        left = room - len(b.rows)
        if left >= 2:
            b.add([])
            wave(b, m.cpus, 100, left - 1)
    else:
        for name, value in (("CPU", m.cpu), ("MEM", m.mem))[:max(1, room)]:
            b.add(meter(b, name, value))
        if room - len(b.rows) >= 1:
            wave(b, m.cpus, 100, min(4, room - len(b.rows)))
    b.stats(found)


def meter(b, name, value, wide=None):
    """CPU ••••••···· 42%, exactly as wide as the box."""
    wide = wide or max(3, len(name))
    text = f"{percent(value):>5}"
    return [(name[:wide].ljust(wide) + " ", b.at("soft")), *text_bar(b.w - wide - 1 - len(text), value or 0, busy(value), b.at), (text, b.at("red" if busy(value) == "red" else "white", True))]


def wave(b, numbers, top, rows, tone="soft"):
    d = Dots(b.w, rows)
    line(d, list(numbers), top, 0, d.h, tone)
    b.draw(d)


# ---------- 2 ----------

PERSON = [("....####....", "...######...", "...######...", "....####....", "............", "..########..", ".##########.", "############", "############", "############", "############", "............"),
          ("..####..", ".######.", ".######.", "..####..", "........", ".######.", "########", "########", "########", "########", "########", "........"),
          ("..####..", ".######.", "..####..", "........", ".######.", "########", "########", "########"),
          (".##.", ".##.", "....", "####", "####", "####"),
          (".#.", ".#.", "###", "###")]


def people(b):
    m = b.m
    many, here = m.number("users"), m.number("here")
    locked = m.number("locked")
    found = [("USERS", many if many is not None else "-", "white"), ("GROUPS", m.facts.get("groups", "-"), "white"),
             ("LOCKED", locked, "orange" if locked else "white") if locked is not None else ("ON NOW", here if here is not None else "-", "orange" if here else "white")]
    room = b.h - b.stats_high(3) - (1 if b.h >= 5 else 0)
    if room >= 2 and many:
        d = Dots(b.w, min(room, 6))
        show = min(many, 5)
        art = next((a for a in PERSON if len(a) <= d.h and (len(a[0]) + 1) * show - 1 <= d.w), None) or next((a for a in PERSON if len(a) <= d.h), None)
        if art:
            gap = 2 if (len(art[0]) + 2) * show - 2 <= d.w else 1
            each = len(art[0]) + gap
            show = min(show, (d.w + gap) // each)
            left = (d.w - each * show + gap) // 2
            for n in range(show):
                on = n >= show - min(show, here or 0)                       # the ones that are logged in now
                for y, row in enumerate(art):
                    for x, ch in enumerate(row):
                        if ch == "#":
                            d.set(left + each * n + x, (d.h - len(art)) // 2 + y, "orange" if on else "white")
            b.draw(d)
    b.stats(found)


# ---------- 3 ----------

def apps(b):
    m = b.m
    up, down, sites = m.running()
    found = [("RUNNING", up, "white"), ("STOPPED", down, "red" if down else "white"), ("SITES", sites if sites is not None else "-", "white")]
    room = b.h - b.stats_high(3) - (1 if b.h >= 9 else 0)
    asked = m.requests()
    numbers, name = (asked, "REQUESTS / MIN" if b.w >= 20 else "PER MIN") if asked else (list(m.talked), "CONNECTIONS NOW" if b.w >= 20 else "CONNECTED")
    if room >= 3:
        d = Dots(b.w, room - 1)
        wide, gap = (3, 1) if d.fine else (2, 1)
        fits = (d.w + gap) // (wide + gap)
        if not asked:                                                   # a look every second: show the highest of a few
            step = max(1, len(numbers) // fits)
            numbers = [max(numbers[i:i + step]) for i in range(len(numbers) % step, len(numbers), step)] if numbers else []
        numbers = numbers[-fits:]
        top = max(numbers, default=0)
        for n, value in enumerate(numbers):
            x = d.w - (len(numbers) - n) * (wide + gap) + gap
            for y in range(max(1, round(d.h * value / top)) if top and value else 1):
                for i in range(wide):
                    d.set(x + i, d.h - 1 - y, "track" if not value else "orange" if n >= len(numbers) - 3 else "white")
        b.draw(d)
        now = str(numbers[-1]) if numbers else ""
        b.add([(name[:b.w - len(now) - 1].ljust(b.w - len(now)), b.at("faint")), (now, b.at("white", True))])
    b.stats(found)


# ---------- 4 ----------

def storage(b):
    m = b.m
    free = m.disks[0][2] if m.disks else None
    saved = m.backup()
    found = [("FREE", system.gigabytes(free) if free is not None else "-", "white"), ("BACKUP", saved or "none", "white" if saved else "orange"), ("SHARES", m.facts.get("shares", "-"), "white")]
    room = b.h - b.stats_high(3) - (1 if b.h >= 5 else 0)
    disks = m.disks[:max(1, room)] if room > 0 else []
    wide = min(max([len(name) for name, _, _ in disks] + [1]), max(3, (b.w + 1) // 3))
    airy = len(disks) * 2 - 1 <= room and b.h >= 9
    if room >= 7 and len(disks) == 1:                                   # one disk in a big box: a thick bar
        name, used, _ = disks[0]
        b.add(meter(b, name, used, wide), [])
        d = Dots(b.w, min(3, room - 2))
        bar(d, 0, 0, d.w, used, busy(used), d.h - 1)
        b.draw(d)
    else:
        if airy and room - (len(disks) * 2 - 1) >= 2:
            b.add([])
        for n, (name, used, _) in enumerate(disks):
            b.add(*([[]] if airy and n else []), meter(b, name if len(name) <= wide else S["dots"] + name[-wide + len(S["dots"]):], used, wide))
    b.stats(found)


# ---------- 5 ----------

def network(b):
    m = b.m
    vpn, ping = m.facts.get("vpn"), m.facts.get("ping")
    found = [("PORTS", m.facts.get("ports", "-"), "white"), ("VPN", "ON" if vpn == "on" else "OFF" if vpn else "-", "green" if vpn == "on" else "white"),
             ("PING", f"{float(ping):.0f} ms" if ping and float(ping) >= 1 else "<1 ms" if ping else "-", "white")]
    down, up = f"IN {asc(chr(0x2193))} {pulse.speed(m.down_now)}", f"OUT {asc(chr(0x2191))} {pulse.speed(m.up_now)}"
    one = len(down) + len(up) + 2 <= b.w
    says = [[(down, b.at("white", True)), (" " * (b.w - len(down) - len(up)), b.at()), (up, b.at("orange", True))]] if one else [[(down, b.at("white", True))], [(up, b.at("orange", True))]]
    low = b.h < 7
    room = b.h - (0 if low else b.stats_high(3)) - len(says) - (1 if b.h >= 9 else 0)
    if room >= 1:
        d = Dots(b.w, room)
        half = d.h // 2
        for numbers, y, tone in ((m.downs, 0, "white"), (m.ups, d.h - half, "orange")):
            line(d, list(numbers), max(list(numbers)[-d.w:] or [0], default=0) or 1, y, half, tone)
        b.draw(d)
    b.add(*says)
    if not low:
        b.stats(found)


# ---------- 6 ----------

def shield(d, tone, fine):
    """The outline of a shield, as high as the picture, and a tick or a cross in it. tone None: it isn't known yet, so it stays empty."""
    high, half = d.h, min(d.h * 0.42, d.w / 2 - 1)
    cx, edge = (d.w - 1) / 2, []
    for y in range(high):
        t = y / max(1, high - 1)
        wide = half if t < 0.45 else half * math.sqrt(max(0, 1 - ((t - 0.45) / 0.55) ** 2))
        edge.append(wide)
    for y, wide in enumerate(edge):
        after = edge[y + 1] if y + 1 < high else 0
        for step in range(int(max(1, round(wide - after)))):            # no gaps where the side runs flat
            d.set(round(cx - wide + step), y, "white")
            d.set(round(cx + wide - step), y, "white")
    for x in range(int(round(cx - half)), int(round(cx + half)) + 1):
        d.set(x, 0 if abs(x - cx) > half * 0.3 else 1 if high > 9 else 0, "white")
    a, mid, c = (cx - half * 0.45, high * 0.45), (cx - half * 0.08, high * 0.68), (cx + half * 0.55, high * 0.25)
    strokes = [] if tone is None else [(a, mid), (mid, c)] if tone != "red" else [((cx - half * 0.4, high * 0.25), (cx + half * 0.4, high * 0.6)), ((cx + half * 0.4, high * 0.25), (cx - half * 0.4, high * 0.6))]
    for (x0, y0), (x1, y1) in strokes:
        n = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
        for i in range(n + 1):
            x, y = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n
            d.set(round(x), round(y), tone)
            if fine:
                d.set(round(x) + 1, round(y), tone)


def security(b):
    m = b.m
    wall, ssh = m.facts.get("firewall"), m.facts.get("ssh")
    tries, updates = m.number("tries"), m.number("updates")
    first = [("FIREWALL", "ON" if wall == "on" else "OFF" if wall else "-", "green" if wall == "on" else "red" if wall else "white"),
             ("FAILED LOGINS" if b.w >= 22 else "FAILED", tries if tries is not None else "-", "orange" if tries else "white")]
    worst = min(m.certs) if m.certs else None
    more = [("UPDATES", updates if updates is not None else "-", "white"), ("CERTS", "OK" if worst > 14 else f"{worst} d", "green" if worst > 14 else "red") if worst is not None else None,
            ("SSH", "ON" if ssh == "on" else "OFF" if ssh else "-", "green" if ssh == "on" else "white")]
    more = [x for x in more if x]
    big = b.h >= 11 and b.w >= 23
    room = b.h - (5 if big else b.stats_high(3)) - (1 if b.h >= 8 else 0)
    fine = Dots(1, 1).fine
    if room >= (2 if fine else 4):
        d = Dots(b.w, min(room, 7))
        shield(d, "red" if wall == "off" else "orange" if wall else None, fine)
        b.draw(d)
    if big:
        while len(b.rows) < b.h - 5:
            b.add([])
        b.stats(first, last=False)
        b.add([])
        b.stats(more)
    else:
        b.stats([*first, *more][:3])


# ---------- 7 ----------

def machines(b):
    p = b.ui.live.pulse
    m, everyone = p.here, p.all
    small = [("PODS", m.number("pods"), "white")] if m.number("pods") is not None else [("SMALL", m.facts.get("small", "-"), "white")]
    found = [("ONLINE", f"{sum(x.state == 'on' for x in everyone)}/{len(everyone)}", "white" if all(x.state != "away" for x in everyone) else "red"), ("VMS", m.facts.get("vms", "-"), "white"), *small]
    under = b.stats_high(3) if b.h >= 5 else 0
    room = max(1, b.h - under - (1 if b.h >= 7 else 0))
    two = b.w >= 22
    name = max(4, min(max(len(x.name) for x in everyone), b.w - 3 - (9 if two else 5)))
    if two and room > len(everyone) and room >= 3:
        each = (b.w - 2 - name - 2) // 2
        b.add([(" " * (3 + name), b.at()), ("CPU".ljust(each + 1), b.at("faint")), ("MEM", b.at("faint"))])
        room -= 1
    rows = everyone if len(everyone) <= room else everyone[:max(1, room - 1)]
    airy = b.h >= 9 and len(rows) * 2 - 1 <= room and len(rows) == len(everyone)
    for n, x in enumerate(rows):
        if airy and n:
            b.add([])
        on = x is p.viewed
        title = x.name if len(x.name) <= name else x.name[:name - len(S["dots"])] + S["dots"]
        row = [(S["on"][:1] + " ", b.at("red" if x.busy else "green" if x.state == "on" else "faint")), (title.ljust(name) + " ", b.at("orange" if on else "white", on))]
        left = b.w - 2 - name - 1
        if x.state != "on":
            row.append((("no answer" if x.state == "away" else asc("connecting\u2026"))[:left], b.at("red" if x.state == "away" else "faint")))
        elif two:
            each = (left - 1) // 2
            row += [*text_bar(each, x.cpu or 0, busy(x.cpu), b.at), (" ", b.at()), *text_bar(each, x.mem or 0, busy(x.mem), b.at)]
        else:
            top = max(x.cpu or 0, x.mem or 0)
            row += text_bar(left, top, busy(top), b.at)
        b.spots.append((len(b.rows), 0, sum(len(t) for t, _ in row), ("server", x.name if not x.here else "")))
        b.add(row)
    if len(rows) < len(everyone) and len(b.rows) < b.h - under:
        b.spots.append((len(b.rows), 0, b.w, ("open", "go:Machines/Many servers")))
        b.add([(f"  {len(everyone) - len(rows)} more {S['sep']}", b.at("faint"))])
    if under:
        b.stats(found)


# ---------- 8 ----------

def pinned(b):
    pins = favorites.pins(b.ui)
    for n, pin in enumerate(pins[:b.h]):
        if n == b.h - 1 and len(pins) > b.h:
            b.spots.append((n, 0, b.w, ("open", "favorites")))
            b.add([(f"{len(pins) - n} more {S['sep']}", b.at("faint"))])
            return
        name = favorites.facts(pin)[0]
        name = name if len(name) <= b.w - 2 else name[:b.w - 2 - len(S["dots"])] + S["dots"]
        b.spots.append((n, 0, len(name) + 2, ("pin", pin)))
        b.add([(S["bullet"] + " ", b.at("orange", True)), (name, b.at("text"))])


DRAWN = {"Keep it running": running, "People and access": people, "Apps and websites": apps, "Files and storage": storage, "Network": network, "Security": security, "Machines": machines,
         "Favorites": pinned}


def screen(ui, scr, w, room):
    """All boxes, as big as the window allows. Returns rows, {item number: where its box is} and the spots that a click finds."""
    items = list(enumerate(scr.items))[1:]
    cols = 4 if w >= 74 else 2
    scr.cols = cols
    gap = 2 if w >= 110 else 1
    lines = -(-len(items) // cols)
    airy = 1 if room >= 34 else 0
    high = max(3, min(18, (room - airy * (lines - 1)) // lines))
    widths = [(w - gap * (cols - 1)) // cols + (n < (w - gap * (cols - 1)) % cols) for n in range(cols)]
    rows, regions, spots = [], {}, []
    for k in range(0, len(items), cols):
        if k and airy:
            rows.append([])
        x0, boxes = 0, []
        for wide, (i, it) in zip(widths, items[k:k + cols]):
            on = scr.sel == i
            pad = 1 if wide < 24 else 2
            b = Box(ui, wide - 2 - 2 * pad, high - 2 - (1 if high >= 11 else 0))
            DRAWN[it.title](b)
            inside, found = b.done()
            above = [[]] if high >= 11 else []                          # a free line under the name in a big box
            left, right = title(ui, it, wide, on, min(widths) >= 24)
            boxes.append(ui.box(wide, left, [[(" " * (pad - 1), ui.at()), *row, (" " * (pad - 1), ui.at())] for row in above + inside], ui.at("orange" if on else "line", bold=on), right))
            spots += [(len(rows) + 1 + len(above) + r, x0 + 1 + pad + a, x0 + 1 + pad + z, does) for r, a, z, does in found]
            regions[i] = (len(rows), len(rows) + high - 1, x0, x0 + wide)
            x0 += wide + gap
        for n in range(high):
            row = []
            for j, box in enumerate(boxes):
                row += ([(" " * gap, 0)] if j else []) + box[n]
            rows.append(row)
    return rows, regions, spots


def title(ui, it, wide, on, two):
    """The number and the name in the upper edge: (left, right)."""
    key = S["star"] if it.kind == "favorites" else it.key.zfill(2) if two else it.key
    name = next((n for n in SHORT.get(it.title, [it.title.upper()]) if len(n) + len(key) + 7 <= wide), SHORT.get(it.title, [it.title.upper()])[-1])
    return [(f" {key} ", ui.at("orange" if it.kind == "favorites" else "faint")), (name + " ", ui.at("orange" if on else "white", bold=True))], ()
