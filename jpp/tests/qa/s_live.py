"""The Live view. Server h1."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 else "h1"
LIVE = "Live view"
HEADS = ["PROGRAM", "SERVICE", "OWNER", "CPU", "MEMORY", "DISK", "NET", "STATE", "PID"]


def live(fresh=False, size=(124, 42), who="root"):
    t = NOW.get("t")
    if t is None or fresh or not t.alive():
        t = NOW["t"] = J(B, size=size, who=who)
    if "Live view" not in t.lines()[0]:
        t.home()
        t.key("1", quiet=0.2)
        t.key("1", quiet=0.2)
        t.read(until=lambda: bool(head(t)), most=8)
        t.read(0.3, 3)
    return t


def head(t):
    """(row, {name: column}) of the line with the headings"""
    for r, ln in enumerate(t.lines()):
        if re.search(r"(?i)\bprogram\b.*\bcpu\b", ln):
            names = {}
            for m in re.finditer(r"[A-Za-z][A-Za-z/]*(?: [a-z]+)?", ln):
                names[m.group(0).upper()] = m.start()
            return r, names
    return None


def rows(t):
    r, names = head(t)
    return [ln for ln in t.lines()[r + 1:38] if ln.strip(" \u2502\u2588") and not re.match(r"^\s*[\u256d\u2570\u2500]", ln)]



COLS = {"PROGRAM": "text", "CPU": "num", "MEMORY": "num", "DISK": "num", "OWNER": "text", "RUNNING": "num", "SERVICE": "text"}
UNIT = {"KB": 1e3, "MB": 1e6, "GB": 1e9, "min": 1, "h": 60, "hours": 60, "hour": 60, "d": 1440, "days": 1440, "day": 1440, "%": 1, "": 1}


def spans(t):
    """{name: (first column, last column)} from one heading to the next"""
    r, _ = head(t)
    line = t.lines()[r].ljust(t.cols)
    found = [(m.start(), m.group(1)) for m in re.finditer(r"(" + "|".join(COLS) + r")\b", line)]
    end = line.rindex("\u2502")
    return r, {n: (c, (found[i + 1][0] if i + 1 < len(found) else end)) for i, (c, n) in enumerate(found)}


def values(t, name):
    """What stands in this column, from top to bottom. Numbers as numbers. The right-aligned ones reach into the column from the left."""
    r, sp = spans(t)
    out = []
    for ln in t.lines()[r + 1:]:
        if not ln.startswith(" \u2502"):
            break
        part = ln.rstrip()
        cells = dict(zip(ORDER, CELLS.match(part).groups())) if CELLS.match(part) else None
        if not cells:
            continue
        v = cells[name].strip()
        if COLS[name] == "num":
            m = re.match(r"([\d.]+)\s*([A-Za-z%]*)", v)
            v = float(m.group(1)) * UNIT.get(m.group(2).replace("/s", ""), 1) if m else -1
        out.append(v)
    return out


ORDER = ["PROGRAM", "CPU", "MEMORY", "DISK", "OWNER", "RUNNING", "SERVICE"]
CELLS = re.compile(r"^ \u2502 (.{28}?)\s*[\u2022\u00b7]+\s+([\d.]+%)\s+[\u2022\u00b7]+\s+([\d.]+ [KMG]B)\s+(\S+(?: [KMG]B/s)?)\s+(\S+)\s+([\d.]+ \w+)\s+(.*?)\s*[\u2502\u2588]$")


def in_order(found, name, turned):
    found = [str(f).lower() for f in found] if COLS[name] == "text" else found
    if name == "SERVICE":                                       # programs without a service come last
        found = [f for f in found if f != "-"]
    want = sorted(found, reverse=(COLS[name] == "num") != turned)
    return found == want or COLS[name] == "num" and all((a >= b * 0.97 - 1) if not turned else (b >= a * 0.97 - 1) for a, b in zip(found, found[1:]))


def press(t, name, dx=1):
    r, sp = spans(t)
    t.mouse(r, sp[name][0] + dx, quiet=0.1, most=1)
    time.sleep(0.7)                                             # so that the next one is no double click
    t.read(0.2, 2)


def mark(t, name):
    r, sp = spans(t)
    a, b = sp[name]
    return "".join(ch for ch in t.lines()[r][a:b] if ch in "\u25bc\u25b2v^")


for name in COLS:
    what = "A to Z" if COLS[name] == "text" else "the biggest on top"
    def first(name=name):
        t = live()
        press(t, "PROGRAM" if name != "PROGRAM" else "CPU")
        press(t, name)
        got = values(t, name)
        assert len(got) > 8 and in_order(got, name, False), (got, t.text())
        assert mark(t, name), t.text()
        return ", ".join(map(str, got[:3]))
    check(LIVE, f"Does a click on the heading {name} sort by it ({what}), with a small arrow next to it?")(first)
    def second(name=name):
        t = live()
        press(t, "PROGRAM" if name != "PROGRAM" else "CPU")
        press(t, name)
        a = mark(t, name)
        press(t, name)
        got = values(t, name)
        assert in_order(got, name, True) and mark(t, name) != a, (got, a, mark(t, name), t.text())
        press(t, name)
        assert in_order(values(t, name), name, False), t.text()
    check(LIVE, f"Does a second click on {name} turn the order round, and a third one back again?")(second)
    def beside(name=name):
        t = live()
        press(t, "PROGRAM" if name != "PROGRAM" else "CPU")
        r, sp = spans(t)
        press(t, name, dx=-1 if name in ("DISK", "RUNNING") else len(name) + 2)       # numbers stand at the right of their column
        assert mark(t, name), t.text()
    check(LIVE, f"Does a click beside the word {name}, still in its column, count as well?")(beside)


@check(LIVE, "Is there no place at all in the line with the headings where a click does nothing?")
def _():
    t = live()
    r, _ = head(t)
    for c in range(4, 118, 6):
        press(t, "PROGRAM")
        was = t.lines()[head(t)[0]]
        t.mouse(r, c, quiet=0.1, most=1)
        time.sleep(0.65)
        t.read(0.2, 1)
        assert t.lines()[head(t)[0]] != was, (c, t.lines()[head(t)[0]])


for size in ((100, 30), (80, 24)):
    def small(size=size):
        t = live(True, size=size)
        r, names = head(t)
        seen = [n for n in COLS if re.search(rf"\b{n[:4]}", t.lines()[r])]
        for n in seen:
            c = t.lines()[r].index(n[:4])
            t.mouse(r, c + 1, quiet=0.1, most=1)
            time.sleep(0.7)
            t.read(0.2, 1)
            assert re.search(rf"{n[:4]}\w* ?[\u25bc\u25b2v^]", t.lines()[head(t)[0]]), (n, t.text())
        assert len(seen) >= 4, seen
        t.end()
        NOW.pop("t")
        return ", ".join(seen)
    check(LIVE, f"In a window of {size[0]} x {size[1]}: does every heading that is there sort when clicked?")(small)

for text, name in (("By CPU", "CPU"), ("By memory", "MEMORY"), ("By disk", "DISK")):
    def button(text=text, name=name):
        t = live()
        press(t, "PROGRAM")
        t.click(text)
        t.read(0.3, 2)
        assert mark(t, name) and in_order(values(t, name), name, False), t.text()
    check(LIVE, f"Does the button '{text}' sort by it with one click?")(button)


@check(LIVE, "Does 'Hold' stop the list from moving, and 'Go on' let it run again?")
def _():
    t = live()
    t.click("Hold")
    t.read(0.3, 2)
    a = [ln for ln in rows(t)]
    time.sleep(5)
    t.read(0.2, 1)
    b = [ln for ln in rows(t)]
    assert a == b and t.has("Go on"), t.text()
    t.click("Go on")
    t.read(0.3, 2)
    assert t.has("Hold")


@check(LIVE, "Do the keys Left and Right go from one heading to the next?")
def _():
    t = live()
    press(t, "PROGRAM")
    t.key("right", quiet=0.3)
    assert mark(t, "CPU"), t.text()
    t.key("left", quiet=0.3)
    assert mark(t, "PROGRAM"), t.text()


@check(LIVE, "Typed 'sort by owner': does it sort by the owner?")
def _():
    t = live()
    t.type("sort by owner")
    t.key("enter", quiet=0.4)
    assert mark(t, "OWNER"), t.text()


@check(LIVE, "Is a program that suddenly uses much CPU on top within 5 seconds, with the right number?")
def _():
    t = live()
    t.click("By CPU")
    d(B, "cp /usr/bin/yes /usr/local/bin/qaburner; nohup timeout 25 qaburner > /dev/null 2>&1 &")
    took = t.read(until=lambda: bool(rows(t)) and "qaburner" in rows(t)[0], most=10)
    assert "qaburner" in rows(t)[0] and took < 6, (took, t.text())
    return f"{took:.1f} s: {' '.join(rows(t)[0].split()[1:5])}"


@check(LIVE, "Is a number over 80 % red, and the calm ones not?")
def _():
    t = live()
    d(B, "nohup timeout 12 sh -c 'for i in 1 2 3 4 5 6; do qaburner >/dev/null & done; wait' >/dev/null 2>&1 &")
    def cpu():
        r, c = [p for p in t.find("CPU ") if p[0] < 10 and p[0] > 5][0]
        m = re.search(r"(\d+)%", t.lines()[r][c:c + 28])
        return (int(m.group(1)) if m else 0), r, c + (m.start() if m else 0)
    t.read(until=lambda: cpu()[0] > 82, most=10)
    n, r, c = cpu()
    tone = t.colours(r, c)[0]
    r2, c2 = t.find("MEMORY ")[0]
    m = re.search(r"(\d+)%", t.lines()[r2][c2:c2 + 28])
    calm = t.colours(r2, c2 + m.start())[0]
    assert n > 80 and tone[0] > 180 and tone[1] < 110, (n, tone)
    assert not (calm[0] > 180 and calm[1] < 60), calm
    return f"{n} %"


@check(LIVE, "Does the memory of the biggest program agree with what Linux says?")
def _():
    t = live()
    press(t, "PROGRAM")
    press(t, "MEMORY")
    row = rows(t)[0]
    name, mem = row.split()[1], values(t, "MEMORY")[0]
    real = [int(x) * 1024 for x in d(B, f"ps -eo rss,comm --sort=-rss | awk '$2 ~ /^{name[:12]}/ {{print $1}}' | head -3").split()]
    assert any(abs(mem - x) < 0.25 * x + 2e7 for x in real), (name, mem, real)
    return f"{name}: {mem / 1e6:.0f} MB, Linux: {real[0] / 1e6:.0f} MB"


def choose(t, name):
    """Write a part of the name, so that only these are there."""
    t.type(name)
    t.read(0.3, 2)
    found = [p for p in t.find(name) if p[0] > head(t)[0] and p[0] < t.rows - 5]
    assert found, t.text()
    return found[0]


def menu(t, name, entry):
    """Right click on the line, and a click on what the menu offers."""
    r, c = choose(t, name)
    t.mouse(r, c + 1, 2)
    t.read(0.2, 1)
    assert t.has(entry), t.text()
    t.click(entry)
    t.read(0.4, 4)


def yes(t):
    """The button that goes ahead, with the mouse. A red question wants a second click."""
    for turn in range(3):
        r = next((n for n, ln in enumerate(t.lines()) if re.search(r"(^|\s)No\b|\bStop\b|Keep it", ln) and n < 8 or "Y  " in ln), None)
        for word in ("Yes, really", "Yes", "Go ahead", "End it", "Restart"):
            if t.has(word) and not head(t):
                t.click(word)
                time.sleep(0.7)
                t.read(0.5, 8)
                break
        else:
            return
    raise AssertionError("no Yes\n" + t.text())


@check(LIVE, "Right click, 'End task', Yes, only with the mouse: is the program really gone?")
def _():
    t = live(True)
    d(B, "cp /usr/bin/sleep /usr/local/bin/qasleeper; nohup qasleeper 900 >/dev/null 2>&1 &")
    time.sleep(2)
    t.read(0.2, 3)
    menu(t, "qasleeper", "End task")
    yes(t)
    for _ in range(20):
        if d(B, "pgrep -x qasleeper; true") == "":
            return
        t.read(0.2, 0.5)
    raise AssertionError(t.text())


@check(LIVE, "Right click, 'Restart the service': does the service really start again?")
def _():
    t = live(True)
    a = d(B, "systemctl show -p MainPID --value cron")
    menu(t, "cron", "Restart the service")
    yes(t)
    t.read(0.5, 4)
    b = d(B, "systemctl show -p MainPID --value cron")
    assert a != b and b != "0", (a, b, t.text())


@check(LIVE, "Right click, 'Lower the priority': does the program really get a lower one?")
def _():
    t = live(True)
    d(B, "nohup qasleeper 800 >/dev/null 2>&1 &")
    time.sleep(2)
    t.read(0.2, 3)
    menu(t, "qasleeper", "Lower the priority")
    for _ in range(4):
        if int(d(B, "ps -o ni= -p $(pgrep -x qasleeper)") or 0) > 0:
            break
        yes(t)
        t.key("enter", quiet=0.4)
    nice = int(d(B, "ps -o ni= -p $(pgrep -x qasleeper)") or 0)
    d(B, "pkill -x qasleeper; true")
    assert nice > 0, (nice, t.text())
    return f"nice {nice}"


@check(LIVE, "Right click, 'Open logs': do the logs of that service open, and does Back return to the Live view?")
def _():
    t = live(True)
    menu(t, "cron", "Open logs")
    t.read(0.5, 6)
    assert "Live view" not in t.crumbs()[-1:] and ("cron" in t.text().lower()), t.text()
    for _ in range(4):
        if head(t):
            break
        t.click("\u25c4 Back", dx=3)
        t.read(0.4, 3)
    assert head(t), t.text()


@check(LIVE, "Does a double click on a program show its details, and Back return to the Live view?")
def _():
    t = live(True)
    r, c = choose(t, "dockerd")
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 6)
    assert "dockerd" in t.text() and not head(t), t.text()
    t.click("\u25c4 Back", dx=3)
    t.read(0.4, 3)
    assert head(t), t.text()


@check(LIVE, "Does a typed word show only the programs with it, and does Esc show all again and stay here?")
def _():
    t = live(True)
    t.type("nginx")
    t.read(0.3, 2)
    got = rows(t)
    assert got and all("nginx" in g or not g.strip(" \u2502\u2588") for g in got), t.text()
    t.key("esc", quiet=0.4)
    assert head(t) and len(rows(t)) > len(got), t.text()


@check(LIVE, "Does the mouse wheel scroll through the list?")
def _():
    t = live(True)
    press(t, "PROGRAM")
    a = rows(t)[0]
    for _ in range(6):
        t.mouse(25, 40, 65, quiet=0.1)
    t.read(until=lambda: rows(t)[0] != a, most=3)
    assert rows(t)[0] != a, t.text()
    for _ in range(9):
        t.mouse(25, 40, 64, quiet=0.1)
    t.read(until=lambda: rows(t)[0].split()[1] == a.split()[1], most=3)
    assert rows(t)[0].split()[1] == a.split()[1], t.text()


@check(LIVE, "Does the chosen line stay on the same program when the order changes?")
def _():
    t = live(True)
    r, c = [p for p in t.find("dockerd") if p[0] > head(t)[0]][0]
    t.mouse(r, c + 1)
    time.sleep(0.7)
    press(t, "MEMORY")
    r, c = [p for p in t.find("dockerd") if p[0] > head(t)[0]][0]
    other = (r + 1 if "dockerd" not in t.lines()[r + 1] else r - 1)
    assert t.colours(r, c) != t.colours(other, c), t.text()


@check(LIVE, "Does the list renew itself at least every 3 seconds?")
def _():
    t = live(True)
    d(B, "nohup timeout 9 qaburner >/dev/null 2>&1 &")
    seen = set()
    end = time.monotonic() + 9
    while time.monotonic() < end:
        t.read(0.05, 0.3)
        seen.add(t.text()[200:])
    assert len(seen) >= 4, len(seen)
    return f"{len(seen)} times in 9 s"


@check(LIVE, "Opened from the home screen with a double click on UP: is it there within 1.5 seconds, and does Back lead Home?")
def _():
    t = live(True)
    t.home()
    r, c = [p for p in t.find("UP") if p[0] > 5][0]
    began = time.monotonic()
    t.mouse(r, c, count=2, quiet=0.02, most=0.1)
    t.read(until=lambda: bool(head(t)), most=8)
    took = time.monotonic() - began
    t.click("\u25c4 Back", dx=3)
    t.read(0.3, 3)
    assert t.at_home() and took < 1.5, (took, t.text())
    return f"{took:.2f} s"


@check(LIVE, "Opened from 'Keep it running': does Back lead to 'Keep it running'?")
def _():
    t = live(True)
    t.click("\u25c4 Back", dx=3)
    t.read(0.3, 3)
    assert t.crumbs() == ["Home", "Keep it running"], t.crumbs()


@check(LIVE, "Does it also work for somebody without admin rights, with the programs of everybody?")
def _():
    d(B, "id qaguest >/dev/null 2>&1 || useradd -m -s /bin/bash qaguest")
    t = live(True, who="qaguest")
    assert head(t) and len(rows(t)) > 8, t.text()
    press(t, "MEMORY")
    assert mark(t, "MEMORY")
    t.end()
    NOW.pop("t")


if __name__ == "__main__":
    run("live", sys.argv[2] if len(sys.argv) > 2 else "")
