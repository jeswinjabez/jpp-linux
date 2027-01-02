"""The home screen: eight boxes, each with a picture made of dots and three numbers under it.

It is made for a window of 124 x 42, where every box is 30 wide and 15 high. In a smaller window the same boxes shrink with
everything in them, and in a bigger one they stay as they are, in the middle. Nothing is ever drawn outside of a box: put()
and Sketch leave out what doesn't fit. What a click on something in a box does is told in spots: every number and every line of
text goes to its own place, the name of the box and what is empty belong to the box, and a picture does nothing at all.
"""
import math

from . import favorites, pulse, system
from .dots import RANK, _BITS
from .theme import S, asc, fine_dots
from .ui import HIGH, WIDE

# Where a click goes to: a place, or a place and then a job there with what it is about.
PICTURE = ("picture", "")       # a click there does nothing
LIVE = ("open", "proc.top", "cpu")
LOGS, DISKS, SAVED, SHARED = (("open", f"go:{p}") for p in ("Keep it running/Logs", "Files and storage/Disks and swap", "Files and storage/Backups and snapshots", "Files and storage/Network shares"))
PEOPLE, GROUPS = ("open", "go:People and access/People"), ("open", "go:People and access/Groups")
RUNS, STANDS = (("open", "go:Apps and websites", "apps.state", which) for which in ("running", "stopped"))
SITES, VISITS, CERTS = (("open", f"go:Websites/{p}") for p in ("Sites", "Site logs", "HTTPS certificates"))
TRAFFIC, PORTS, VPN, PING = (("open", f"go:Network/{p}") for p in ("Traffic", "Ports", "VPN", "Test a connection"))
WALL, LOGINS, LOGIN = (("open", f"go:Security/{p}") for p in ("Firewall", "Who logged in", "Remote login"))
UPDATES = ("open", "go:Keep it running/Updates and sources")
SERVERS, VMS, PODS = ("open", "go:Machines/Many servers"), ("open", "go:Machines/Virtual machines"), ("open", "go:Apps and websites/Kubernetes")

# The names on the boxes, the longest one that fits is used.
SHORT = {"Keep it running": ["KEEP IT RUNNING", "RUNNING"], "People and access": ["PEOPLE & ACCESS", "PEOPLE"], "Apps and websites": ["APPS & WEBSITES", "APPS"],
         "Files and storage": ["FILES & STORAGE", "FILES"], "Network": ["NETWORK"], "Security": ["SECURITY"], "Machines": ["MACHINES"], "Favorites": ["FAVORITES"]}


class Box:
    """One box while it is drawn. w, h: how big it is with its lines. room: how many rows there are for the picture, from
    row 2 on. spots: [(row, from, to, what a click does)]"""

    def __init__(self, ui, w, h):
        self.ui, self.w, self.h, self.cells, self.spots = ui, w, h, {}, []
        self.pad = 2 if w >= 24 else 1
        self.wide = w - 2 * self.pad
        self.room = max(0, h - 5)
        self.whole = w >= WIDE and h >= HIGH
        self.m = ui.live.pulse.viewed

    def put(self, row, col, text, tone="white", bold=False):
        for n, ch in enumerate(str(text)):
            if 0 < row < self.h - 1 and 0 < col + n < self.w - 1:
                self.cells[row, col + n] = ch, tone, bold

    def spot(self, row, col, wide, does):
        self.spots.append((row, max(1, col), min(self.w - 1, col + wide), does))

    def area(self, row, col, wide, high, does):
        """The same for what has more rows than one."""
        for y in range(max(1, row), min(self.h - 1, row + high)):
            self.spot(y, col, wide, does)

    def rows(self, on=False):
        """The box as rows of (text, colour), each exactly w wide."""
        tone = "orange" if on else "line"
        out = [[(S["tl"] + S["h"] * (self.w - 2) + S["tr"], self.ui.at(tone, bold=on))]]
        for y in range(1, self.h - 1):
            row, text, was = [(S["v"], self.ui.at(tone, bold=on))], "", ("white", False)
            for x in range(1, self.w - 1):
                ch, *how = self.cells.get((y, x), (" ", *was))
                if tuple(how) != was and text:
                    row.append((text, self.ui.at(was[0], bold=was[1])))
                    text = ""
                text, was = text + ch, tuple(how)
            out.append(row + [(text, self.ui.at(was[0], bold=was[1])), (S["v"], self.ui.at(tone, bold=on))])
        return out + [[(S["bl"] + S["h"] * (self.w - 2) + S["br"], self.ui.at(tone, bold=on))]]

    def name(self, key, names, starred=False):
        """The number in grey and the name in white."""
        at = 3 if self.pad == 2 else 1
        key = key.zfill(2) if self.pad == 2 and not starred else key
        after = at + (3 if self.pad == 2 else 2)
        self.put(1, at, key, "faint")
        self.put(1, after, next((n for n in names if after + len(n) < self.w), names[-1]), "white", True)

    # ---------- the numbers under the picture ----------
    def stats(self, places, *found):
        """found: (name, shorter name, value, tone, what a click does). They stand next to each other, the value under its name.
        places: the columns in a whole box."""
        found = [(*f, "white", None)[:5] for f in found]
        top = self.h - 3
        if self.h < 5:                                      # one line for everything
            while found and self.h == 4:
                sizes = [len(short) + 1 + len(value) for _, short, value, _, _ in found]
                gap = next((g for g in (2, 1) if self.pad + sum(sizes) + g * (len(found) - 1) < self.w - 1), 0)
                if gap or len(found) == 1:
                    break
                found.pop()
            col = self.pad
            for _, short, value, tone, does in found if self.h == 4 else ():
                self.put(2, col, short, "faint")
                self.put(2, col + len(short) + 1, value, tone, True)
                if does:
                    self.spot(2, col, len(short) + 1 + len(value), does)
                col += len(short) + 1 + len(value) + gap
            return
        for n in (3, 2, 1):
            for which in (0, 1):
                parts = [(f[which], *f[2:]) for f in found[:n]]
                sizes = [max(len(name), len(value)) for name, value, _, _ in parts]
                ends = [*places[1:n], self.w - 1]
                if self.w == WIDE and not which and all(col + size < end for col, size, end in zip(places, sizes, ends)):
                    cols = places
                    break
                spare = self.wide - sum(sizes) - 1 * (n - 1)
                if spare >= 0:
                    gap = 1 + min(5, spare // max(1, n - 1))
                    cols = [self.pad + sum(sizes[:i]) + gap * i for i in range(n)]
                    break
            else:
                continue
            break
        else:
            return
        for (name, value, tone, does), size, col, after in zip(parts, sizes, cols, [*cols[1:n], self.w]):
            self.put(top, col, name, "faint")
            self.put(top + 1, col, value, tone, True)
            if does:                                        # up to the next number, so it is easy to hit
                self.area(top, col, max(size, after - col - 1), 2, does)

    def meter(self, row, name, percent, wide, does=None):
        """/var  •••••····· 58%, from one side of the box to the other."""
        left, end = 3 if self.pad == 2 else 1, self.w - self.pad - 1
        text = percent_of(percent)
        bar = end - 3 - 1 - (left + wide + 1)
        self.put(row, left, name[:wide], "faint")
        on = int(bar * min(100, percent or 0) / 100)
        self.put(row, left + wide + 1, S["full_dot"] * on, "red" if hot(percent) else "orange" if (percent or 0) > 65 else "white")
        self.put(row, left + wide + 1 + on, S["empty"] * (bar - on), "track")
        self.put(row, end - len(text), text, "red" if hot(percent) else "white")
        if does:
            self.spot(row, left, end - left, does)


class Sketch:
    """A picture in a box, at a row and a column and so many letters big. x, y: always counted in the small dots, 2 x 4 in each
    letter. With a font that doesn't have them, the same picture is drawn with ". :", which is 1 x 2."""

    def __init__(self, box, row, col, wide, high):
        self.box, self.row, self.col, self.wide, self.high = box, row, col, wide, high
        self.fine, self.found = fine_dots(), {}

    def dot(self, x, y, tone="white"):
        x, y = int(round(x)), int(round(y))
        if not (0 <= x < self.wide * 2 and 0 <= y < self.high * 4):
            return
        at, bit = (self.row + y // 4, self.col + x // 2), _BITS[x % 2, y % 4] if self.fine else 1 + y % 4 // 2
        bits, old = self.found.get(at, (0, tone))
        self.found[at] = bits | bit, tone if RANK[tone] >= RANK[old] else old

    def done(self):
        for (row, col), (bits, tone) in self.found.items():
            self.box.put(row, col, chr(0x2800 + bits) if self.fine else ("", S["high"], ".", ":")[bits], tone)


def hot(percent):
    return (percent or 0) > system.BUSY


def percent_of(n):
    return "-" if n is None else f"{n}%"


def count(n):
    return "-" if n is None else str(n)


def short(text):
    """14 d -> 14d, 25 GB -> 25G: there is little room for a number."""
    return text.replace(" min", "m").replace(" ", "").replace("GB", "G").replace("TB", "T").replace("MB", "M")


def smooth(numbers, many):
    """The last so many numbers, without corners. Before there are enough, the first one stands for what came earlier."""
    found = [n for n in numbers if n is not None][-many - 2:]
    if not found:
        return []
    found = [found[0]] * (many + 2 - len(found)) + found
    return [(a + 2 * b + c) / 4 for a, b, c in zip(found, found[1:], found[2:])]


def heights(numbers, least):
    """The numbers from 0 (the lowest one) to 1 (the highest one). least: a difference that is at least worth the whole height."""
    low = min(numbers)
    wide = max(max(numbers) - low, least)
    return [(n - low) / wide for n in numbers]


# ---------- 1 ----------

def running(b):
    m = b.m
    high = 5 if b.room >= 5 and b.wide >= 20 else min(4, b.room)
    if high >= 3 and b.wide >= 4 * high:
        half = b.wide // 2
        b.area(2, 1, b.w, b.room, PICTURE)
        for n, (name, value) in enumerate((("CPU", m.cpu), ("MEM", m.mem))):
            left = b.pad + n * (b.wide - half) + (half - 2 * high) // 2
            ring(b, 2, left, high, value)
            text = count(value)
            middle = 2 + (high - 1) // 2
            b.put(middle, left + (2 * high - len(text)) // 2, text, "red" if hot(value) else "white", True)
            if high > 3:
                b.put(middle + 1, left + high - 2, name, "faint")
        left = b.room - high
        if left >= 2:
            wave(b, 2 + b.room - (3 if left >= 5 else 2), list(m.cpus))
    elif b.room:
        for n, (name, value) in enumerate((("CPU", m.cpu), ("MEM", m.mem))[:b.room]):
            b.meter(2 + n, name, value, 3, PICTURE)
    disk = m.disks[0][1] if m.disks else None
    b.stats((2, 11, 19), ("DISK", "DISK", percent_of(disk), "red" if hot(disk) else "white", DISKS),
            ("UP", "UP", short(pulse.short_time(m.up)) if m.up is not None else "-", "white", LIVE), ("LOGS", "LOGS", ">", "orange", LOGS))


def ring(b, row, col, high, percent, fine=None):
    """A round dial of 60 dots, on from the top and with the clock."""
    s = Sketch(b, row, col, 2 * high, high)
    s.fine = s.fine if fine is None else fine
    across, down = 2 * high - 1, (4 * high - 1) / 2
    for i in range(60):
        a = -math.pi / 2 + 2 * math.pi * i / 60
        s.dot(across + (down - 1) * math.cos(a), down + (down - 1) * math.sin(a), "orange" if i < (percent or 0) * 60 / 100 else "white")
    s.done()


def wave(b, row, numbers):
    """How busy the processor was, second by second. The highest moment is orange."""
    s = Sketch(b, row, b.pad, b.wide, 2)
    found = smooth(numbers, b.wide * 2)
    if found:
        top = max(range(len(found)), key=lambda i: (found[i], i))
        flat = max(found) - min(found) < 1
        for x, n in enumerate(heights(found, 8)):
            s.dot(x, 7 - 7 * n, "orange" if abs(x - top) < 3 and not flat else "white")
    s.done()


# ---------- 2 ----------

def people(b):
    m = b.m
    many, locked, root = m.number("users"), m.number("locked"), m.number("rooted") or 0
    here = (m.number("here") or 0) + root
    exist = max(many or 0, here - root) + root              # root counts as one of them while it is logged in
    active = min(here, 5 if here >= exist else 4)           # somebody who isn't here stays visible
    high = min(5, b.room)
    if high >= 2:
        size = min(1, b.wide * 2 / 48, high * 4 / 20)
        s = Sketch(b, 3 if b.room >= 6 else 2, b.pad + (1 if b.wide >= 26 else 0), min(24, b.wide), high)
        for p in range(5):                                  # always five of them: orange is logged in now, white exists, the grey ones don't
            tone = "orange" if p >= 5 - active else "white" if p >= 5 - exist else "track"
            x = (6 + p * 9) * size
            for i in range(16):
                a = 2 * math.pi * i / 16
                s.dot(x + 3 * size * math.cos(a), (5 + 3 * math.sin(a)) * size, tone)
            for i in range(12):
                a = math.pi + math.pi * i / 11
                s.dot(x + 4 * size * math.cos(a), (17 + 4 * math.sin(a)) * size, tone)
        s.done()
        b.area(2, 1, b.w, b.room, PICTURE)
    b.stats((2, 12, 21), ("USERS", "USERS", count(many), "white", PEOPLE), ("GROUPS", "GRPS", count(m.number("groups")), "white", GROUPS),
            ("LOCKED", "LOCK", count(locked), "orange" if locked else "white", PEOPLE))


# ---------- 3 ----------

def apps(b):
    """The visits of the websites, minute by minute. Without any, what goes through the network. A bar as high as half the
    picture is the average of the last two hours, so the bars go up when there is more to do than usual, and down when there is less."""
    m = b.m
    up, down, sites = m.running()
    many, high = min(24, b.wide), min(5, b.room - 1)
    asked = m.requests(many)
    moved = m.traffic(many)
    numbers, usual, lately = asked or moved or ([0] * many, 0, None)
    does = VISITS if asked else TRAFFIC
    if high >= 1:
        row = 3 if b.room >= 7 else 2
        left = b.pad + (1 if b.wide >= 26 else 0)
        s = Sketch(b, row, left, many, high)
        floor = high * 4 - 1
        for i, value in enumerate(numbers):
            for y in range(0, min(floor, max(1, round(floor / 2 * value / usual))) if value and usual else 1, 2):
                s.dot(i * 2, floor - y, "track" if not value else "orange" if i >= many - 3 else "white")
        s.done()
        under = row + high + (1 if b.room >= 8 else 0)
        now = str(numbers[-1]) if asked else pulse.amount(lately)
        words = [("REQUESTS / MIN", now), ("PER MIN", now)] if asked else [("VOLUME / MIN", now), ("PER MIN", now)]
        name, value = next(((n, v) for n, v in words if len(n) + 1 + len(v) <= b.wide), ("", now if len(now) <= b.wide else ""))
        b.put(under, left, name, "faint")
        b.put(under, left + len(name) + bool(name), value, "white", True)
        b.area(2, 1, b.w, under - 2, PICTURE)
        b.spot(under, left, many, does)
        if under + 1 <= b.room + 1:                         # the average, and the other thing that is worth knowing
            others, says, there = (("VOLUME", "VOL"), pulse.amount(lately), does) if asked else (("CONNECTED", "CONN"), count(m.talks), PORTS)
            mean = (f"{usual:.0f}" if usual >= 10 else f"{usual:.1f}") if asked else pulse.amount(usual) if moved else "-"
            b.put(under + 1, left, "AVG", "faint")
            b.put(under + 1, left + 4, mean)
            b.spot(under + 1, left, 5 + len(mean), does)
            at = left + 6 + len(mean)
            other = next((n for n in others if at + len(n) + 1 + len(says) < b.w - 1), None)
            if other:
                b.put(under + 1, at, other, "faint")
                b.put(under + 1, at + len(other) + 1, says)
                b.spot(under + 1, at, len(other) + 1 + len(says), there)
    b.stats((2, 12, 21), ("RUNNING", "RUN", count(up if m.known else None), "white", RUNS), ("STOPPED", "STOP", count(down if m.known else None), "orange" if down else "white", STANDS), ("SITES", "SITES", count(sites), "white", SITES))


# ---------- 4 ----------

def storage(b):
    m = b.m
    free = m.disks[0][2] if m.disks else None
    airy = b.room >= 8 and len(m.disks) <= 4
    room = 4 if airy else b.room
    disks = m.disks if len(m.disks) <= room else m.disks[:max(0, room - 1)]
    names = [n if len(n) <= 9 else "/" + n.rstrip("/").split("/")[-1][:8] for n, _, _ in disks]
    wide = min(max([6 if b.pad == 2 else 4] + [len(n) for n in names]), 9 if b.pad == 2 else 6)
    for n, (_, used, _) in enumerate(disks):
        b.meter(3 + 2 * n if airy else 2 + n, names[n], used, wide, DISKS)
    if len(disks) < len(m.disks) and room:
        b.put(1 + room, 3 if b.pad == 2 else 1, f"{len(m.disks) - len(disks)} more", "faint")
        b.spot(1 + room, 3 if b.pad == 2 else 1, 9, DISKS)
    b.stats((2, 11, 21), ("FREE", "FREE", short(system.gigabytes(free)) if free is not None else "-", "white", DISKS), ("BACKUP", "BACKUP", m.saved_at() or ("none" if m.known else "-"), "white" if m.saved_at() or not m.known else "orange", SAVED),
            ("SHARES", "SHARE", count(m.number("shares")), "white", SHARED))


# ---------- 5 ----------

def network(b):
    m = b.m
    vpn, ping = m.facts.get("vpn"), m.facts.get("ping")
    says = min(2, b.room)
    high = min(4, b.room - says)
    row = 3 if b.room >= 8 else 2
    if high >= 1:
        s = Sketch(b, row, b.pad, b.wide, high)
        size = high / 4
        for numbers, middle, swing, tone in ((m.downs, 6, 4, "white"), (m.ups, 10, 3, "orange")):
            found = [math.sqrt(n) for n in smooth(numbers, b.wide * 2)]             # so that a big download doesn't make all others flat
            for x, n in enumerate(heights(found, 20) if found else []):
                s.dot(x, (middle + swing - 2 * swing * n) * size, tone)
        s.done()
        b.area(2, 1, b.w, row + high - 2, PICTURE)
    under = row + high + (1 if b.room >= 7 else 0)
    for n, (name, arrow, value, tone) in enumerate((("IN", "\u2193", m.down_now, "white"), ("OUT", "\u2191", m.up_now, "orange"))[:says]):
        b.put(under + n, b.pad, name, "faint")
        b.put(under + n, b.pad + len(name) + 1, f"{asc(arrow)} {pulse.speed(value)}", tone)
        b.spot(under + n, b.pad, b.wide, TRAFFIC)
    b.stats((2, 10, 18), ("PORTS", "PORTS", count(m.number("ports")), "white", PORTS), ("VPN", "VPN", "ON" if vpn == "on" else "OFF" if vpn else "-", "green" if vpn == "on" else "white", VPN),
            ("PING", "PING", f"{float(ping):.0f}ms" if ping and float(ping) >= 1 else "<1ms" if ping else "-", "white", PING))


# ---------- 6 ----------

def shield(b, row, col, high, tone):
    """The outline of a shield, and a tick or a cross in it. tone None: it isn't known yet, so it stays empty."""
    s, size = Sketch(b, row, col, 2 * high, high), high / 5
    for i in range(30):
        t = i / 29
        w = 9 * (1 - t ** 2.2)
        s.dot((10 - w) * size, (2 + t * 17) * size)
        s.dot((10 + w) * size, (2 + t * 17) * size)
    for x in range(1, 20):
        s.dot(x * size, 2 * size)
    for x, y in {None: [], "red": [(7, 7), (13, 7), (8.5, 9), (11.5, 9), (10, 11), (8.5, 13), (11.5, 13)]}.get(tone, [(6, 10), (8, 12), (10, 14), (12, 12), (14, 10), (16, 8)]):
        s.dot(x * size, y * size, tone)
    s.done()


def security(b):
    m = b.m
    wall, ssh = m.facts.get("firewall"), m.facts.get("ssh")
    tries, updates = m.number("tries"), m.number("updates")
    worst = min(m.certs) if m.certs else None
    big = b.room >= 7
    high = min(5, b.room)
    if high >= 2:
        left = 3 if b.pad == 2 else 1
        shield(b, 3 if big else 2, left, high, "red" if wall == "off" else "orange" if wall else None)
        b.area(2, 1, left + 2 * high, b.room, PICTURE)
        left = 16 if b.w >= WIDE else left + 2 * high + 1
        says = [("FIREWALL", {"on": "ON", "off": "OFF"}.get(wall, "-"), {"on": "green", "off": "red"}.get(wall, "white"), WALL),
                ("FAILED LOGINS" if left + 13 < b.w else "FAILED", count(tries), "orange" if tries else "white", LOGINS)]
        for n, (name, value, tone, does) in enumerate(says[:b.room // 2]):
            row = (4 if big else 2) + n * (3 if big else 2)
            b.put(row, left, name, "faint")
            b.put(row + 1, left, value, tone, True)
            b.area(row, left, b.w - 1 - left, 2, does)
    b.stats((2, 12, 19), ("UPDATES", "UPDT", count(updates), "orange" if updates else "white", UPDATES), ("CERTS", "CERT", "-" if worst is None else "OK" if worst > 14 else f"{worst}d", "red" if worst is not None and worst <= 14 else "white", CERTS),
            ("SSH", "SSH", "ON" if ssh == "on" else "OFF" if ssh else "-", "white", LOGIN))


# ---------- 7 ----------

def machines(b):
    """All servers, this one first. The orange one is the one that all the boxes are about. When there are more than fit, that one
    makes room, because its name stands in the first line of the screen. Under them the virtual machines that run here and aren't
    in the list yet: a click adds them."""
    p = b.ui.live.pulse
    everyone = [*p.all, *p.strangers]
    if len(everyone) > (4 if b.room >= 8 else b.room):
        everyone.remove(p.viewed)
    airy = b.room >= 8 and len(everyone) <= 4
    room = 4 if airy else b.room
    rows = everyone if len(everyone) <= room else everyone[:max(0, room - 1)]
    left, bar = 3 if b.pad == 2 else 1, 6 if b.pad == 2 else 4
    first = 3 if airy or len(rows) < room and b.room >= 6 else 2
    at = 16 if b.w >= WIDE else b.w - b.pad - 1 - bar
    full = ("\u28ff" if airy else "\u2836") if fine_dots() else ":"
    for n, x in enumerate(rows):
        row = first + (2 * n if airy else n)
        name, wide = x if isinstance(x, str) else x.name, at - left - 3
        name = name if len(name) <= wide else name[:wide - len(S["dots"])] + S["dots"]
        if isinstance(x, str):
            says = "connect" if at + 7 < b.w - 1 else ">"
            b.put(row, left, S["on"][:1], "faint")
            b.put(row, left + 2, name)
            b.put(row, at, says, "orange")
            b.spot(row, left, at + len(says) - left, ("vm", x))
            continue
        b.put(row, left, S["on"][:1], "red" if x.state == "away" or x.busy else "green" if x.state == "on" else "faint")
        b.put(row, left + 2, name, "orange" if x is p.viewed and len(everyone) > 1 else "white", x is p.viewed and len(everyone) > 1)
        if x.state == "away":
            b.put(row, at, full * (bar // 3), "orange")
        else:
            busy = max(x.cpu or 0, x.mem or 0)
            lit = max(1, round(bar * busy / 100)) if busy else 0
            b.put(row, at, full * bar, "track")
            b.put(row, at, full * lit, "red" if hot(busy) else "faint")
        b.spot(row, left, at + bar - left, ("server", x.name if not x.here else ""))
    if len(rows) < len(everyone) and room:
        b.put(1 + room, left, f"{len(everyone) - len(rows)} more >", "faint")
        b.spot(1 + room, left, 9, SERVERS)
    b.stats((2, 12, 19), ("ONLINE", "ON", f"{sum(x.state == 'on' for x in p.all)}/{len(p.all)}", "white", SERVERS),
            ("VMS", "VMS", count(b.m.number("vms") or (0 if b.m.known else None)), "white", VMS), ("PODS", "PODS", count(b.m.number("pods") or (0 if b.m.known else None)), "white", PODS))


# ---------- 8 ----------

def pinned(b):
    pins = favorites.pins(b.ui)
    left, hint = 3 if b.pad == 2 else 1, "search an item to pin it"
    rows = b.h - 3                                              # no numbers here, so there is room up to the last line
    if b.h >= 8:
        text = hint if left + len(hint) < b.w else "pin an item"
        last = b.h - (3 if b.h >= HIGH - 3 else 2)
        b.put(last, left, text, "faint")
        b.spot(last, left, len(text), ("open", "favorites"))
        rows = last - 3
    airy = len(pins) * 2 - 1 <= rows - 1 and b.h >= HIGH - 3
    for n, pin in enumerate(pins[:max(0, rows)]):
        row = 3 + 2 * n if airy else 2 + n
        if n == rows - 1 and len(pins) > rows:
            b.put(row, left, f"{len(pins) - n} more >", "faint")
            b.spot(row, left, 9, ("open", "favorites"))
            return
        name = favorites.facts(pin)[0]
        name = name if left + 2 + len(name) < b.w else name[:b.w - 3 - left - len(S["dots"])] + S["dots"]
        b.put(row, left, S["bullet"], "orange")
        b.put(row, left + 2, name)
        b.spot(row, left, len(name) + 2, ("pin", pin))


DRAWN = {"Keep it running": running, "People and access": people, "Apps and websites": apps, "Files and storage": storage, "Network": network, "Security": security, "Machines": machines,
         "Favorites": pinned}


# ---------- all of it ----------

def screen(ui, scr, w, room):
    """All boxes, as big as the window allows. Returns rows, {item number: where its box is} and the spots that a click finds."""
    items = list(enumerate(scr.items))[1:]
    cols = scr.cols = 4 if w >= 74 else 2
    lines = -(-len(items) // cols)
    airy = 1 if room >= 2 * HIGH + 1 or 22 <= room and room % 2 else 0
    high = max(4, min(HIGH, (room - airy * (lines - 1)) // lines))
    widths = [(w - cols + 1) // cols + (n < (w - cols + 1) % cols) for n in range(cols)]
    rows, regions, spots = [], {}, []
    for k in range(0, len(items), cols):
        if k and airy:
            rows.append([])
        left, boxes = 0, []
        for wide, (i, it) in zip(widths, items[k:k + cols]):
            b = Box(ui, wide, high)
            star = it.kind == "favorites"
            b.name(S["star"] if star else it.key, SHORT.get(it.title, [it.title.upper()]), star)
            DRAWN[it.title](b)
            boxes.append(b.rows(scr.marked and scr.sel == i))
            spots += [(len(rows) + r, left + a, left + z, does) for r, a, z, does in b.spots]
            regions[i] = (len(rows), len(rows) + high - 1, left, left + wide)
            left += wide + 1
        for n in range(high):
            row = []
            for j, box in enumerate(boxes):
                row += ([(" ", 0)] if j else []) + box[n]
            rows.append(row)
    return rows, regions, spots

