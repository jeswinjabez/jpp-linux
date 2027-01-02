"""Every section with the mouse: opens, looks right, all its jobs start and can be left again. s_screens.py SERVER PART/PARTS"""
from qa import *
from jpp import spec
B = sys.argv[1] if len(sys.argv) > 1 and __name__ == "__main__" else "h1"
PART, PARTS = map(int, (sys.argv[2] if len(sys.argv) > 2 and __name__ == "__main__" else "1/1").split("/"))
SLOW, NOTES, DEEP = [], [], {}
LEGENDS = ("can't be undone", "asks first", "ask first", "can\u2019t be undone", "Enter opens", "enter opens", "ask anything in plain", "Try typing")
NAMES = {"Keep it running": "KEEP IT RUNNING", "People and access": "PEOPLE & ACCESS", "Apps and websites": "APPS & WEBSITES", "Files and storage": "FILES & STORAGE", "Network": "NETWORK", "Security": "SECURITY", "Machines": "MACHINES"}


def tidy(t):
    boxes_ok(t)
    low = t.text()
    for w in LEGENDS:
        assert w not in low, f"the text {w!r} is on the screen\n{low}"


def card(t, title, nth=0):
    """Where a card with this title is: its first row. Scrolls down to it."""
    for turn in range(40):
        found = []
        for r, c in t.find(title):
            line = t.lines()[r].ljust(t.cols)
            after = line[c + len(title):].lstrip()
            before = line[:c][-14:]                              # a picture of a few characters may stand before it
            if r > 2 and after[:1] in ("\u2502", "\u2588", "") and re.search(r"[\u2502\u25ba>][^\w]*$", before) and re.search("[\u256d\u250c]", t.lines()[r - 1]):
                found.append((r, c))
        if not found:                                           # a long name goes on in the next line, or ends with dots
            for r in range(3, t.rows - 1):
                for m in re.finditer(r"[\u2502\u25ba>][^\w\u2502]*((?:[^\u2502]){4,}?)\s*(?=[\u2502\u2588])", t.lines()[r].ljust(t.cols)):
                    head = m[1].strip()
                    below = t.lines()[r + 1].ljust(t.cols)[m.start(1):m.end(1) + 2].strip(" \u2502\u2588\u2026")
                    if len(head) > 5 and re.search("[\u256d\u250c]", t.lines()[r - 1]) and (head.endswith("\u2026") and title.startswith(head[:-1].strip()) or title.startswith(head + " ") and below and title[len(head) + 1:].startswith(below[:8])):
                        found.append((r, m.start(1)))
        if len(found) > nth:
            return found[nth]
        was = t.text()
        t.mouse(t.rows // 2, t.cols // 2, 65, quiet=0.06)
        if t.text() == was:
            break
    raise AssertionError(f"no card {title!r}\n{t.text()}")


def top(t):
    for _ in range(25):
        was = t.text()
        t.mouse(t.rows // 2, t.cols // 2, 64, quiet=0.06)
        if t.text()[200:] == was[200:]:
            return


def on_cards(t, label):
    """Is this the screen with the cards again? Pages can have the same name in the line at the top."""
    if re.search(r"[\u256d\u250c]\u2500 \d \u2500", t.text()):
        return True
    try:
        for r, c in t.find(label):
            if re.search("[\u256d\u250c]", t.lines()[r - 1]) and re.search(r"[\u2502\u25ba>][^\w]*$", t.lines()[r][:c][-14:]):
                return True
    except IndexError:
        pass
    return False


def body(t):
    return "\n".join(t.lines()[1:])


def core(t):
    """The screen without the numbers that change by themselves."""
    return "\n".join(ln for ln in t.lines()[1:] if "CPU" not in ln)


def double(t, at, until, most=12):
    began = time.monotonic()
    t.raw(f"\x1b[<0;{at[1] + 2};{at[0] + 1}M\x1b[<0;{at[1] + 2};{at[0] + 1}m")
    time.sleep(0.05)
    t.raw(f"\x1b[<0;{at[1] + 2};{at[0] + 1}M\x1b[<0;{at[1] + 2};{at[0] + 1}m")
    t.read(until=until, most=most)
    took = time.monotonic() - began - 0.05
    t.read(0.12, 2)
    return took


def box(t, name):
    """From Home into a box, with a double click on its name."""
    t.home()
    at = [p for p in t.find(NAMES[name]) if p[0] > 3][0]
    return double(t, at, lambda: t.crumbs()[-1:] == [name])


def into(t, area, sub=None):
    """(seconds for the last click)"""
    way = ([area["inside"]] if area["inside"] else []) + [area["name"]]
    first = sub["options"][0]["label"] if sub and not sub.get("direct") else area["subs"][0]["name"] if area["subs"] else "More"
    if t.crumbs() == ["Home", *way, *([sub["name"]] if sub else [])]:
        top(t)
        if on_cards(t, first):
            return 0
    took = box(t, way[0]) if way[0] in NAMES else None
    if took is None:                                            # Settings: the sun at the top
        t.home()
        t.click("Settings")
        t.read(0.3, 3)
        took = 0
    for name in way[1:] + ([sub["name"]] if sub else []):
        here = t.crumbs()
        took = double(t, card(t, name), lambda: t.crumbs() == here + [name])
        assert t.crumbs() == here + [name], f"a double click on {name} gave {t.crumbs()}\n{t.text()}"
    return took


def back(t):
    t.click("\u25c4 Back", dx=3, quiet=0.12)
    t.read(0.12, 3)


def get():
    if "t" not in NOW or not NOW["t"].alive():
        NOW["t"] = J(B)
    return NOW["t"]


def screen_check(area, sub):
    def fn():
        t = get()
        t.home()
        took = into(t, area, sub)
        tidy(t)
        if sub and not sub.get("direct"):
            for o in sub["options"]:
                card(t, o["label"])
        back(t)
        want = ["Home", *([area["inside"]] if area["inside"] else []), area["name"]][:None if sub else -1]
        assert t.crumbs() == want or len(want) < 2 and t.at_home(), f"Back gave {t.crumbs()}"
        assert took < 1, f"it took {took:.1f} s"
        small = NOW.get("small")
        if small is None or not small.alive():
            small = NOW["small"] = J(B, size=(80, 24))
        small.home()
        small.type("open " + (sub or area)["name"].lower())
        small.key("enter", quiet=0.3)
        if (sub or area)["name"] in small.text():
            tidy(small)
        return f"{took:.2f} s"
    return fn


def settle(t, moved, section, label, most=45):
    """After a click on a job: wait until something is there. Gives what it is. Two jobs in a row can have the same answer, so
    what counts is that something moved in between."""
    end = time.monotonic() + most
    t.read(until=moved, most=6)
    while time.monotonic() < end:
        t.read(0.25, 4)
        text = t.text()
        if t.dead:
            return "dead"
        if "j++ " + VERSION not in t.lines()[0]:
            return "program"
        if t.has("One moment"):
            continue
        if re.search(r"(?im)(\.\.\.|\u2026)\s*(\u2502\s*)?$|Looking|looking|Asking|Reading|Searching|Measuring|This can take", "\n".join(t.lines()[2:7])) and t.crumbs() == section:
            continue
        if t.crumbs() == section and on_cards(t, label):
            return "message" if moved() else "nothing"
        return "page"
    return "waits"


def job_check(area, sub, jobs, more):
    def fn():
        t = get()
        bad, kinds, what = [], {}, ""
        section = ["Home", *([area["inside"]] if area["inside"] else []), area["name"], *([sub["name"]] if sub else [])]
        for name, o in [("", o) for o in jobs] + [("More", o) for o in more]:
            label = o["label"]
            try:
                if not t.alive():
                    t = get()
                if what == "message":                            # the next job can have the same answer: away with this one first
                    t.home()
                into(t, area, sub)
                here = section
                if name:
                    here = section
                    for turn in range(8):                       # each page of More may have one more
                        here = here + ["More"]
                        double(t, card(t, "More"), lambda: t.crumbs() == here)
                        assert t.crumbs() == here, t.crumbs()
                        try:
                            card(t, label)
                            break
                        except AssertionError:
                            top(t)
                    DEEP[label] = turn + 2
                at = card(t, label)
                t.mouse(*at, quiet=0.1)                          # one click: it is chosen, and nothing happens
                assert t.crumbs() == here, f"one click already opened {t.crumbs()}"
                time.sleep(0.62)
                was, some = core(t), []

                def moved():
                    if not some and core(t) != was:
                        some.append(1)
                    return bool(some)
                began = time.monotonic()
                double(t, at, lambda: moved() and t.crumbs() != here or t.dead, most=0.5)
                what = settle(t, moved, here, label)
                took = time.monotonic() - began
                kinds[what] = kinds.get(what, 0) + 1
                if took > 5:
                    SLOW.append((round(took, 1), o["action"]))
                text = t.text()
                if "Traceback" in text and "The last mistake in j++ itself" not in text or "went wrong inside j++" in text:
                    bad.append(f"{label}: a fault inside j++\n{text}")
                if what in ("dead", "nothing", "waits"):
                    bad.append(f"{label}: {what}\n{text}")
                if what == "program":                           # a Linux program has the whole window: its own keys
                    for k in ("^c", "q", "enter", "esc", ":q!\r", "^d", "enter"):
                        t.key(k, quiet=0.4, most=3)
                        if t.crumbs():
                            break
                    else:
                        bad.append(f"{label}: this program doesn't end\n{t.text()}")
                for w in LEGENDS:
                    if w in text and not re.search(r"(?m)^.*(Yes|No)\b", text):
                        bad.append(f"{label}: the text {w!r}\n{text}")
                for turn in range(14):                          # out again, only with clicks on Back
                    if t.crumbs() == here and on_cards(t, label):
                        break
                    if t.has("\u25c4 Back"):
                        back(t)
                    else:
                        bad.append(f"{label}: no Back here\n{t.text()}")
                        t.key("esc", quiet=0.3)
                    t.read(0.1, 1)
                else:
                    bad.append(f"{label}: no way out with Back\n{t.text()}")
                    t.home()
            except AssertionError as e:
                bad.append(f"{label}: {e}")
                t = get()
                t.home()
        NOTES.append((area["name"], sub and sub["name"], kinds))
        assert not bad, f"{len(bad)} of {len(jobs) + len(more)}:\n" + "\n".join(bad)
        return f"{len(jobs) + len(more)} jobs: {kinds}"
    return fn


AREAS = [*spec.BOXES, *[a for a in spec.AREAS if a not in spec.BOXES]]
n = 0
for area in AREAS:
    path = " > ".join(filter(None, ("Home", area["inside"], area["name"])))
    items = [(None, [], area["more"])] if area["more"] or not area["subs"] else []
    for sub in area["subs"]:
        if sub.get("direct"):
            items.append((sub, None, None))
        else:
            items.append((sub, sub["options"], sub["more"]))
    for sub, jobs, more in items:
        n += 1
        if n % PARTS != PART % PARTS:
            continue
        where = path + (" > " + sub["name"] if sub else " > More")
        if sub and jobs is not None:
            check("Screens with the mouse", f"{where}: does it open with a double click in less than a second, is every box whole at 124x42 and 80x24, no explaining texts, and does Back go one step up?")(screen_check(area, sub))
            check("Every job with the mouse", f"{where}: do all {len(jobs) + len(more)} jobs start with the mouse alone, and does a click on Back always lead out again?")(job_check(area, sub, jobs, more))

if __name__ == "__main__":
    if "--list" in sys.argv:
        print(len(CHECKS))
    else:
        run(f"screens-{PART}", sys.argv[3] if len(sys.argv) > 3 else "")
        print("slow:", sorted(SLOW, reverse=True)[:25])
