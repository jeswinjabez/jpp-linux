"""Pictures made of dots, drawn with letters.

A terminal has no pictures, but one letter can hold several dots. Braille letters hold 2 x 4 of them. PuTTY's usual fonts
don't have those, so there it is 1 x 2: "." ":" and a high dot. Both kinds of dot stand as far apart from left to right as
from top to bottom, so a circle stays round. Every dot that shows a number is counted: 82 percent lights 82 of 100 dots.
"""
import math

from . import theme
from .theme import S

# Which tone wins when two of them share a letter.
RANK = {"track": 0, "faint": 1, "soft": 2, "white": 3, "green": 4, "orange": 5, "red": 6}
_BITS = {(0, 0): 1, (0, 1): 2, (0, 2): 4, (1, 0): 8, (1, 1): 16, (1, 2): 32, (0, 3): 64, (1, 3): 128}


class Dots:
    """cols, rows: the room in letters. w, h: the same room in dots."""

    def __init__(self, cols, rows):
        self.cols, self.rows = max(0, cols), max(0, rows)
        self.fine = theme.fine_dots()
        self.w, self.h = (self.cols * 2, self.rows * 4) if self.fine else (self.cols, self.rows * 2)
        self.cells, self.letters = {}, {}

    def set(self, x, y, tone="white"):
        x, y = int(x), int(y)
        if not (0 <= x < self.w and 0 <= y < self.h):
            return
        cell, bit = ((x // 2, y // 4), _BITS[x % 2, y % 4]) if self.fine else ((x, y // 2), 1 + y % 2)
        bits, old = self.cells.get(cell, (0, "track"))
        if bits and RANK.get(tone, 3) < RANK.get(old, 3):
            tone = old
        elif bits and not self.fine and RANK.get(tone, 3) > RANK.get(old, 3) and old == "track":
            bits = 0                                    # a dot that is off makes room for one that is on
        self.cells[cell] = (bits | bit, tone)

    def write(self, col, row, text, tone="white"):
        """Real letters over the dots, like the number in a ring."""
        for n, ch in enumerate(text):
            if 0 <= col + n < self.cols and 0 <= row < self.rows:
                self.letters[col + n, row] = (ch, tone)

    def lines(self, at):
        """Rows of (text, colour), each exactly cols wide. at: gives the colour for a tone."""
        out = []
        for y in range(self.rows):
            row, text, was = [], "", None
            for x in range(self.cols):
                if (x, y) in self.letters:
                    ch, tone = self.letters[x, y]
                elif (x, y) in self.cells:
                    bits, tone = self.cells[x, y]
                    ch = chr(0x2800 + bits) if self.fine else ("", S["high"], ".", ":")[bits]
                else:
                    ch, tone = " ", was
                if tone != was and text:
                    row.append((text, at(was)))
                    text = ""
                text, was = text + ch, tone
            out.append(row + ([(text, at(was))] if text else []))
        return out


def lit(count, percent):
    """How many of so many dots are on. Never none for a little, and never all before it is full."""
    if percent is None or count < 1:
        return 0
    n = round(count * min(100, max(0, percent)) / 100)
    return max(1, n) if percent > 0 and n < count else n if percent >= 100 or n < count else count - 1


def ring(d, cx, cy, r, percent, tone, thick=1):
    """A circle of dots, on from the top and with the clock."""
    for t in range(thick):
        seen, n = [], max(8, int(2 * math.pi * (r - t) * 1.6))
        for i in range(n):
            a = 2 * math.pi * i / n
            spot = (round(cx + (r - t) * math.sin(a)), round(cy - (r - t) * math.cos(a)))
            if spot not in seen:
                seen.append(spot)
        on = lit(len(seen), percent)
        for i, (x, y) in enumerate(seen):
            d.set(x, y, tone if i < on else "track")


def bar(d, x, y, w, percent, tone, high=2):
    """A bar of dots from left to right."""
    on = lit(w, percent)
    for i in range(w):
        for j in range(high):
            d.set(x + i, y + j, tone if i < on else "track")


def line(d, numbers, top, y0, high, tone, filled=False):
    """The last numbers as a line of dots, the newest at the right. top: the number that reaches the upper edge."""
    numbers = [n for n in numbers if n is not None][-d.w:]
    for i, n in enumerate(numbers):
        x = d.w - len(numbers) + i
        up = round((high - 1) * min(1, max(0, n) / top)) if top else 0
        for y in range(0 if filled else up, up + 1):
            d.set(x, y0 + high - 1 - y, tone)


def text_bar(width, percent, tone, at):
    """A bar in one line of letters: [(text, colour)], exactly width wide. The part that is off has other dots, so it
    can be read without colours too."""
    on = lit(width, percent)
    return [(S["full_dot"] * on, at(tone)), (S["empty"] * (width - on), at("faint"))] if width > 0 else []


# ---------- the pictures on the cards of the first screen of each box ----------

WIDE, HIGH = 12, 10             # in dots
_DRAWN = """
gear          lines         beat          down          clock
....#..#....  ##.########.  ............  .....##.....  ....####....
.#.##..##.#.  ............  ....#.......  .....##.....  ..##....##..
..########..  ##.######...  ....#.......  .....##.....  .#...o....#.
.###....###.  ............  ...#.#..o...  .....##.....  #....o.....#
##...oo...##  oo.ooooooooo  ...#.#..o...  ..#..##..#..  #....o.....#
##...oo...##  ............  ###..#.o.ooo  ...#.##.#...  #....oooo..#
.###....###.  ##.#######..  .....#.o....  ....####....  #..........#
..########..  ............  ......#.....  .....##.....  .#........#.
.#.##..##.#.  ##.#####....  ......#.....  oooooooooooo  ..##....##..
....#..#....  ............  ............  oooooooooooo  ....####....

bell          chart         server        chip          person
.....##.....  ..........oo  ############  ..#..##..#..  ....####....
....####....  ..........oo  #........oo#  ..#..##..#..  ...######...
...######...  .......##.oo  #..####..oo#  .##########.  ...######...
..########..  .......##.oo  ############  .#........#.  ....####....
..########..  ....##.##.oo  #........oo#  ##..oooo..##  ............
..########..  ....##.##.oo  #..####..oo#  ##..oooo..##  ..oooooooo..
..########..  .##.##.##.oo  ############  .#........#.  .oooooooooo.
.##########.  .##.##.##.oo  #........oo#  .##########.  .oooooooooo.
............  .##.##.##.oo  #..####..oo#  ..#..##..#..  .oooooooooo.
....oooo....  ############  ############  ..#..##..#..  .oooooooooo.

gauge
....####....
..##....##..
.#.......o#.
#.......o..#
#......o...#
#.....o....#
#....oo....#
.#...oo...#.
............
.##########.

people        crown         stars         key           building
..##....##..  o....oo....o  ............  ............  ....####....
.####..####.  oo..oooo..oo  #.#..#.#..#.  ..####......  ....####....
.####..####.  ooo.oooo.ooo  .#....#..###  .#....#.....  ############
..##....##..  oooooooooooo  #.#..#.#..#.  #......#oooo  #.#.#..#.#.#
.....oo.....  oooooooooooo  ............  #......#oooo  ############
.##.oooo.##.  .oooooooooo.  oooooooooooo  #......#...o  #.#.#..#.#.#
###..oo..###  ............  ............  .#....#...oo  ############
##.oooooo.##  .##########.  .##########.  ..####......  #.#..oo..#.#
##.oooooo.##  .##########.  .##########.  ............  #.#..oo..#.#
##.oooooo.##  ............  ............  ............  #####oo#####

badge         sand          globe         cylinder      cube
############  ############  ...######...  ..########..  .....##.....
#..........#  .#........#.  .##..##..##.  ##........##  ...##..##...
#.##..####.#  ..#.oooo.#..  #...#..#...#  ##........##  .##......##.
#.##.......#  ...#.oo.#...  #...#..#...#  #.########.#  #..##..##..#
#oooo.####.#  ....#oo#....  oooooooooooo  #..........#  #....##....#
#oooo......#  ....#.o#....  oooooooooooo  ##........##  #....oo....#
#oooo.####.#  ...#..o.#...  #...#..#...#  #.oooooooo.#  #....oo....#
#..........#  ..#..oo..#..  #...#..#...#  #..........#  .##..oo..##.
############  .#.oooooo.#.  .##..##..##.  ##........##  ...##oo##...
............  ############  ...######...  ..########..  .....oo.....

wheel         envelope      window        folder        sheetlock
.....##.....  ############  ############  .#####......  ########....
..#..##..#..  ##........##  #oo........#  #.....#.....  #......##...
...#.##.#...  #.##....##.#  ############  #......#####  #.###...#...
.....##.....  #...#..#...#  #..........#  #..........#  #.......#...
######oo####  #....##....#  #.####.###.#  #oooooooooo#  #.##.oooooo.
####oo######  #..........#  #..........#  #oooooooooo#  #....o....o.
.....##.....  #..........#  #.###..###.#  #oooooooooo#  #...oooooooo
...#.##.#...  #.......ooo#  #..........#  #oooooooooo#  #...oooooooo
..#..##..#..  #.......ooo#  #..........#  #oooooooooo#  #...oooooooo
.....##.....  ############  ############  ############  ####oooooooo

bin           share         press         cloud         disk
....oooo....  ....####....  ....##......  ....####....  ############
############  ....####....  ....##......  ..##....#...  #....##....#
............  .....##.....  ..######....  .#.......##.  #..##..##..#
.##########.  .....##.....  ...####.....  #.........##  #.#..oo..#.#
.#.#.##.#.#.  .##########.  ....##......  #..........#  #.#..oo..#.#
.#.#.##.#.#.  .#...##...#.  oooooooooooo  .##########.  #..##..##..#
.#.#.##.#.#.  .#...##...#.  oooooooooooo  .....oo.....  #....##....#
.#.#.##.#.#.  oooo.oooo.oo  ....##......  ...o.oo.o...  #........oo#
.#.#.##.#.#.  oooo.oooo.oo  ...####.....  ....oooo....  #.######.oo#
.##########.  oooo.oooo.oo  ..######....  .....oo.....  ############

tray          boxlock       stack         plug
.....oo.....  ............  .##########.  ############
.....oo.....  ....oooo....  ############  #........oo#
...oooooo...  ...o....o...  .##########.  ############
....oooo....  ...o....o...  ............  .....##.....
.....oo.....  ############  .oooooooooo.  .....##.....
#..........#  #....oo....#  oooooooooooo  .....##.....
#..........#  #....oo....#  .oooooooooo.  ....oooo....
###......###  #.....o....#  ............  ###.oooo.###
############  #..........#  .##########.  ....oooo....
############  ############  ############  ............

pin           tag           book          socket        ping
...######...  ######......  #####..#####  ############  ............
..########..  #.....##....  #...#..#...#  #..........#  .##......##.
.###.oo.###.  #.o.....##..  #.##.##.##.#  #.########.#  ####....####
.##.oooo.##.  #.........##  #....##....#  #.#.#..#.#.#  .##.o.oo.##.
.###.oo.###.  #..####.....#  #.##.##.##.#  #.#.#..#.#.#  ....o.o.....
..########..  #.........##  #....##....#  #.#.#..#.#.#  ..o.o.o.o...
...######...  #.......##..  #.oo.##.oo.#  #.########.#  ....o.o.....
....####....  #.....##....  #....##....#  #...oooo...#  .##.o.oo.##.
.....##.....  ######......  #####..#####  #...oooo...#  ####....####
.....##.....  ............  .....##.....  ############  .##......##.

wifi          route         updown        tunnel        lan
...######...  ##........##  ..##....oo..  ............  ....####....
.##......##.  ##........##  .####...oo..  ....####....  ....####....
#...####...#  .#.......o..  ######..oo..  ..##....##..  .....##.....
..##....##..  ..#.....o...  ..##....oo..  .#..oooo..#.  .##########.
.#...##...#.  ...#...o....  ..##....oo..  #..o....o..#  .#...##...#.
...##..##...  ....#.o.....  ..##....oo..  #..o.oo.o..#  .#...##...#.
............  .....#......  ..##....oo..  #..o.oo.o..#  ###.oooo.###
.....oo.....  ....o.#.....  ..##..oooooo  #..o.oo.o..#  ###.oooo.###
.....oo.....  ##.o...#..##  ..##...oooo.  ############  ###.oooo.###
............  ##........##  ..##....oo..  ............  ............

more          shield        prompt        eye           fence
............  .....##.....  ############  ............  .#..#..#..#.
............  ..###..###..  #..........#  ....####....  ###########.
............  ##........##  #.##.......#  ..##....##..  .#..#..#..#.
............  #........oo#  #...##.....#  .#...oo...#.  .#..#..#..#.
.oo..oo..oo.  #.......oo.#  #.....##...#  #...oooo...#  oooooooooooo
.oo..oo..oo.  #.oo...oo..#  #...##.....#  #...oooo...#  oooooooooooo
............  .#.oo.oo..#.  #.##.oooo..#  .#...oo...#.  .#..#..#..#.
............  ..#.ooo..#..  #..........#  ..##....##..  .#..#..#..#.
............  ...##..##...  #..........#  ....####....  ###########.
............  .....##.....  ############  ............  .#..#..#..#.

shielddown    back          tick          bug           paper
.....##.....  ....####....  ..........oo  ..#......#..  ############
..###..###..  ..##....##..  .........oo.  ...#....#...  #..........#
##...oo...##  #.#........#  ########oo..  ....####....  #.########.#
#....oo....#  ##.....o...#  #......oo.#.  .#.##oo##.#.  #..........#
#....oo....#  ###....o...#  #.oo..oo..#.  ..#######...  #.#######..#
#..oooooo..#  .......o...#  #..oooo...#.  ##.#.oo.#.##  #..........#
.#..oooo..#.  ....ooo....#  #...oo....#.  ..########..  #.####.ooo.#
..#..oo..#..  #..........#  #.........#.  .#.######.#.  #......ooo.#
...##..##...  .##......##.  ###########.  #...####...#  ########o#o#
.....##.....  ...######...  ............  ............  .......o...o

vault         lock          screen        sliders       camera
############  ....####....  ############  ..oo........  ....####....
#....##....#  ...#....#...  #..........#  ############  ############
#..##..##..#  ..#......#..  #.oooooo...#  ..oo........  #..........#
#.#..oo..#.#  ..#......#..  #..........#  ............  #...####..o#
#.#.o..o.#.#  .oooooooooo.  #.oooo.....#  .......oo...  #..#....#..#
#.#..oo..#.#  .oooo..oooo.  #..........#  ############  #..#.oo.#..#
#..##..##..#  .oooo..oooo.  ############  .......oo...  #..#.oo.#..#
#....##....#  .ooooo.oooo.  .....##.....  ............  #..#....#..#
############  .oooooooooo.  ...######...  ....oo......  #...####...#
.##......##.  .oooooooooo.  ............  ############  ############

power
.....##.....
..#..##..#..
.##..##..##.
.#...##...#.
#....##....#
#....oo....#
#..........#
.#........#.
.##......##.
...######...

disc          penguin       rack          limits
...######...  ....####....  #####..#####  ............
.##......##.  ...######...  #..o#..#..o#  ############
#..........#  ...#.##.#...  #####..#####  #ooooooo...#
#...####...#  ...##oo##...  .....##.....  ############
#..#.oo.#..#  ..########..  #####..#####  ............
#..#.oo.#..#  .##......##.  #..o#..#..o#  ############
#...####...#  .#........#.  #####..#####  #ooo.......#
#..........#  .#........#.  .....##.....  ############
.##......##.  ..#......#..  #####..#####  ............
...######...  .oooo..oooo.  #..o#..#..o#  ............
"""
# The card and its picture.
PICTURE = {
    "Live view": "gauge",
    "Services": "gear", "Logs": "lines", "Processes": "beat", "Updates and sources": "down", "Scheduled jobs": "clock", "Alerts": "bell",
    "Monitoring": "chart", "Server basics": "server", "Kernel and Debian": "chip", "People": "person", "Groups": "people", "Admin rights": "crown",
    "Passwords": "stars", "Login keys": "key", "Company login": "building", "Roles": "badge", "Limits and sessions": "sand", "Websites": "globe",
    "Databases": "cylinder", "Containers": "cube", "Kubernetes": "wheel", "Mail server": "envelope", "Browser": "window", "Browse files": "folder",
    "Permissions": "sheetlock", "Trash": "bin", "Network shares": "share", "Compress": "press", "Sync and cloud": "cloud", "Disks and swap": "disk",
    "Backups and snapshots": "tray", "Encrypted backups": "boxlock", "RAID and volumes": "stack", "Disk limits and SFTP": "limits",
    "Network disks": "plug", "IP address": "pin", "Server name": "tag", "DNS": "book", "Ports": "socket", "Test a connection": "ping", "Wi-Fi": "wifi",
    "Cards and routes": "route", "Traffic": "updown", "VPN": "tunnel", "Local network": "lan", "More": "more", "Firewall": "shield",
    "Remote login": "prompt", "Who logged in": "eye", "Break-in protection": "fence", "Security updates": "shielddown", "History": "back",
    "Checks": "tick", "Encrypted disks": "boxlock", "Viruses and changes": "bug", "Own certificates": "paper", "Passwords and keys": "vault",
    "Locks": "lock", "Virtual machines": "screen", "Size and parts": "sliders", "Snapshots": "camera", "Installation discs": "disc",
    "Linux systems": "penguin", "Many servers": "rack",
    "System": "server", "Devices": "plug", "Network and internet": "globe", "People and login": "people", "Time and language": "clock", "Power and start": "power", "Storage": "disk", "Programs": "window", "Updates": "down",
    "Notifications": "bell", "Protection": "shield", "Advanced": "sliders"}


def _read():
    found = {}
    for block in _DRAWN.strip().split("\n\n"):
        head, *rows = block.split("\n")
        parts = [r.split() for r in rows]
        for n, name in enumerate(head.split()):
            found[name] = [p[n][:WIDE] for p in parts]
    return found


_ART = _read()


def size():
    """(columns, rows) that a picture of a card takes."""
    return (WIDE // 2, -(-HIGH // 4)) if theme.fine_dots() else (WIDE, HIGH // 2)


def picture(card, at):
    """The rows of the picture on a card, or None when it has none."""
    art = _ART.get(PICTURE.get(card))
    if not art:
        return None
    d = Dots(*size())
    for y, row in enumerate(art):
        for x, ch in enumerate(row):
            if ch != ".":
                d.set(x, y, "orange" if ch == "o" else "white")
    return d.lines(at)
