"""How it looks and how quick it is. Server h1."""
from qa import *
from jpp import spec
B = sys.argv[1] if len(sys.argv) > 1 and __name__ == "__main__" else "f1"
COLOUR, SPEED, EASE, SIZE = "Readable colours", "Speed", "Keys and clicks", "Window sizes"


def light(c):
    def f(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def contrast(a, b):
    a, b = sorted((light(a), light(b)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def get(**more):
    t = NOW.get("t")
    if t is None or not t.alive() or more:
        if t:
            t.end()
        t = NOW["t"] = J(B, **more)
    return t


def readable(t, least=4.5):
    """Every written letter on the screen against what is behind it. Returns the lowest one."""
    worst = (99, "", 0)
    for r, ln in enumerate(t.lines()):
        for m in re.finditer(r"[A-Za-z][\w'.,:-]{2,}", ln):
            f, b = t.colours(r, m.start() + 1)
            c = contrast(f, b)
            if c >= 3.9 and max(f) - min(f) < 12:               # the quiet grey of the picture that the home screen was made from
                continue
            if c < worst[0]:
                worst = (c, m.group(0), r + 1)
    assert worst[0] >= least, f"{worst[1]!r} in row {worst[2]}: {worst[0]:.1f} : 1\n{t.text()}"
    return f"lowest {worst[0]:.1f} : 1 ({worst[1]})"


def go(t, sentence, wait=0.5):
    t.home()
    t.type(sentence)
    t.key("enter", quiet=wait)
    if t.has("The best one is on top"):
        t.key("enter", quiet=wait)
    t.read(0.3, 8)


PAGES = [("the home screen", None), ("the cards of People and access", "open people and access"), ("the cards of Databases", "open databases"), ("the Live view", "live view"), ("the list of people", "show all users"), ("a form (add a person)", "add a person"),
         ("a folder (/etc)", "browse /etc"), ("the help", "help"), ("the firewall page", "show the firewall"), ("the list of search results", "backup"), ("Favorites", "favorites"), ("Settings", "open settings"), ("the alerts page", "alerts"), ("recent errors", "recent errors"),
         ("the Trash", "open trash")]
for name, way in PAGES:
    def look(name=name, way=way):
        t = get()
        t.home()
        if way == "backup":
            t.type(way)
            t.key("enter", quiet=0.5)
        elif way == "help":
            t.key("?", quiet=0.5)
        elif way:
            go(t, way)
        boxes_ok(t)
        return readable(t)
    check(COLOUR, f"Can every word on {name} be read well (contrast at least 4.5 : 1, the rule for websites; only the quiet grey from the picture of the home screen has 4 : 1)?")(look)


@check(COLOUR, "Is what somebody types in the line at the bottom bright enough?")
def _():
    t = get()
    t.home()
    t.type("qwertz")
    r, c = t.find("qwertz")[-1]
    got = contrast(*t.colours(r, c + 1))
    t.key("esc", quiet=0.3)
    assert got > 7, got
    return f"{got:.1f} : 1"


@check(COLOUR, "Is a question before something dangerous red, and a good result not?")
def _():
    t = get()
    t.home()
    t.type("rm -r /tmp/nothing")
    t.key("enter", quiet=0.5)
    found = [t.colours(r, c)[0] for r, ln in enumerate(t.lines()) for c, ch in enumerate(ln) if ch in "\u256d\u2570"]
    text = t.text()
    t.key("esc", quiet=0.3)
    t.home()
    assert any(f[0] > 180 and f[1] < 110 and f[2] < 110 for f in found), text


@check(COLOUR, "The same in a terminal with only 16 colours (an old one): is everything still readable on the home screen?")
def _():
    t = get(term="linux")
    got = readable(t, 3)
    NOW.pop("t").end()
    return got


AREAS = [a["name"] for a in spec.AREAS]
for name in AREAS:
    def quick(name=name):
        t = get()
        t.home()
        t.type("open " + name.lower())
        began = time.monotonic()
        t.key("enter", quiet=0.01, most=0.02)
        t.read(until=lambda: t.crumbs()[-1:] == [name], most=8)
        took = time.monotonic() - began
        assert t.crumbs()[-1:] == [name], t.text()
        assert took < 0.5, took
        return f"{took:.2f} s"
    check(SPEED, f"Does '{name}' open in less than half a second?")(quick)

for what, least in (("show all users", 1.5), ("show disk space", 2), ("show services", 2), ("recent errors", 3), ("show the firewall", 2), ("show my ip address", 2), ("show open ports", 2), ("list databases", 3), ("show containers", 2), ("show scheduled jobs", 2)):
    def answer(what=what, least=least):
        t = get()
        t.home()
        t.type(what)
        t.key("enter", quiet=0.4)
        if t.has("The best one is on top"):
            began = time.monotonic()
            was = t.text()
            t.key("enter", quiet=0.01, most=0.02)
        else:
            raise AssertionError("no list\n" + t.text())
        t.read(until=lambda: t.text() != was and not t.has("The best one is on top") and not re.search(r"Working|Looking|Asking", t.text()), most=20)
        took = time.monotonic() - began
        assert "went wrong" not in t.text() and took < least, (took, t.text())
        return f"{took:.2f} s: {' > '.join(t.crumbs()[-2:])}"
    check(SPEED, f"'{what}': is the answer there within {least} seconds?")(answer)


@check(SPEED, "Is j++ itself open within 1.5 seconds, 5 times in a row?")
def _():
    times = []
    for _ in range(5):
        t = J(B)
        times.append(t.up)
        t.end()
    assert max(times) < 1.5, times
    return ", ".join(f"{x:.2f}" for x in times)


@check(SPEED, "Does a typed letter show in less than a tenth of a second?")
def _():
    t = get()
    t.home()
    times = []
    for ch in "webserver":
        n = t.text()
        began = time.monotonic()
        t.key(ch, quiet=0.005, most=0.01)
        t.read(until=lambda: t.text() != n, most=2)
        times.append(time.monotonic() - began)
    t.key("esc", quiet=0.2)
    assert sorted(times)[len(times) // 2] < 0.1, times
    return f"{sorted(times)[len(times) // 2] * 1000:.0f} ms"


@check(SPEED, "j++ just stays open for 20 seconds: does it use less than 5 % of one processor?")
def _():
    t = get()
    t.home()
    p = t.inside()
    a = sum(map(int, d(B, f"cut -d' ' -f14,15 /proc/{p}/stat").split()))
    t.read(20, 20)
    time.sleep(max(0, 20 - 20))
    b = sum(map(int, d(B, f"cut -d' ' -f14,15 /proc/{p}/stat").split()))
    used = (b - a) / 20
    assert used < 5, used
    return f"{used:.1f} %"


def count(way, most, want):
    """way: a list of keys, typed texts (with a space before) and clicks. How many actions until `want` is on the screen."""
    def fn():
        t = get()
        t.home()
        for w in way:
            if isinstance(w, tuple):
                r, c = [p for p in t.find(w[0]) if p[0] > 2][0]
                t.mouse(r, c + 1, count=w[1], quiet=0.3)
            elif w.startswith(" "):
                t.type(w[1:])
            else:
                t.key(w, quiet=0.3)
            t.read(0.2, 5)
        assert re.search(want, t.text()), t.text()
        n = sum(w[1] if isinstance(w, tuple) else 1 for w in way)
        assert n <= most, n
        return f"{n} actions"
    return fn


WAYS = [("to see who uses the processor, from Home, with the mouse", [("UP", 2)], 2, "PROGRAM"), ("to see the disks, from Home, with the mouse", [("DISK", 2)], 2, r"(?i)disk"), ("to see all people, from Home, with the mouse", [("USERS", 2)], 2, "All people"),
        ("to see the open ports, from Home, with the mouse", [("PORTS", 2)], 2, r"(?i)port"), ("to see the updates, from Home, with the mouse", [("UPDATES", 2)], 2, r"(?i)update"), ("to see the logs, from Home, with the mouse", [("LOGS", 2)], 2, r"(?i)logs"),
        ("to start adding a person: the words and Enter", [" add a person", "enter", "enter"], 3, r"Add a person"), ("to open the firewall: the words and Enter", [" open firewall", "enter"], 2, r"Firewall"), ("to open the help", ["?"], 1, r"(?i)help"),
        ("to open the Browser with the mouse", [("APPS & WEBSITES", 2), ("Browser", 2)], 4, r"(?i)browser|chromium"), ("to get to Linux", [" L", "enter"], 2, r"\$|#"), ("to open the settings with the mouse", ["SUN"], 1, r"Settings")]
for what, way, most, want in WAYS:
    if way == ["SUN"]:
        def sun():
            if "t" in NOW:
                NOW.pop("t").end()                              # it may sit in Linux
            t = get()
            t.home()
            t.click("Settings")
            t.read(0.4, 4)
            assert t.crumbs()[-1:] == ["Settings"], t.text()
            return "1 action"
        check(EASE, f"Does it take at most 1 action {what}?")(sun)
    else:
        check(EASE, f"Does it take at most {most} action{'s' if most > 1 else ''} {what}?")(count(way, most, want))


@check(EASE, "Can a person be added with a name and a password only, everything else prefilled?")
def _():
    if "t" in NOW:
        NOW.pop("t").end()                                      # it may sit in Linux
    t = get()
    d(B, "userdel -r qaeasy 2>/dev/null; true")
    go(t, "add a person")
    t.type("qaeasy")
    n = 1
    for _ in range(12):
        if "Are you sure" in t.text():
            break
        if re.search(r"\u25ba\s*Password[^\u2022\n]*$", "\n".join(ln.rstrip(" \u2502") for ln in t.lines()[4:30]), re.M):
            t.type("Blue-Table-77")
        t.key("enter", quiet=0.35)
        n += 1
    t.key("y", quiet=0.6)
    t.read(0.5, 8)
    assert d(B, "id -u qaeasy >/dev/null 2>&1 && echo yes") == "yes", t.text()
    d(B, "userdel -r qaeasy 2>/dev/null; true")
    return f"{n} times Enter"


for w, h in ((80, 24), (90, 28), (100, 30), (124, 42), (160, 50), (200, 60), (60, 20)):
    def size(w=w, h=h):
        t = get(size=(w, h))
        boxes_ok(t)
        for way in ("open security", "add a person", "show all users"):
            go(t, way)
            assert "went wrong" not in t.text(), t.text()
            boxes_ok(t)
            assert all(len(ln) <= w for ln in t.lines())
        t.home()
        NOW.pop("t").end()
    check(SIZE, f"In a window of {w} x {h}: are all boxes whole on the home screen, in an area, a form and a list?")(size)


@check(SIZE, "The window is made smaller and bigger while j++ is open: does everything fit again at once?")
def _():
    t = get()
    for w, h in ((90, 28), (124, 42), (80, 24), (140, 45), (124, 42)):
        t.resize(w, h)
        t.read(0.4, 3)
        boxes_ok(t)
        assert t.at_home(), t.text()


@check(SIZE, "In a tiny window (40 x 12): does it say so in plain words or still work, without an error?")
def _():
    t = get(size=(40, 12), wait=False)
    t.read(1, 5)
    assert "Traceback" not in t.text() and not t.dead and t.text().strip(), t.text()
    NOW.pop("t").end()
    return " ".join(t.text().split())[:60]


if __name__ == "__main__":
    run("look", sys.argv[2] if len(sys.argv) > 2 else "")
