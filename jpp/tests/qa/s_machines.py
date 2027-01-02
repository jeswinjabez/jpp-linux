"""Machines: switching between real servers. h1 is where j++ is open, h2 (db-02) and the whole machine (vm-big) are the others."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 and __name__ == "__main__" else "h1"
M = "Machines"
LIST = [{"name": "db-02", "host": SECOND, "user": "root", "port": 22, "groups": []}, {"name": "vm-big", "host": BIG, "user": BIG_LOGIN, "port": BIG_PORT, "groups": []}]
TITLES = ["KEEP IT RUNNING", "PEOPLE & ACCESS", "APPS & WEBSITES", "FILES & STORAGE", "NETWORK", "SECURITY", "MACHINES"]


def servers(rows):
    d(B, "mkdir -p /etc/jpp; cat > /etc/jpp/servers.json", data=json.dumps(rows), ok=True)


def far(name, cmd):
    """A command on the other server."""
    s = next(x for x in LIST if x["name"] == name)
    return d(B, f"ssh -p {s['port']} -o BatchMode=yes -o ConnectTimeout=20 {s['user']}@{s['host']} {__import__('shlex').quote(('sudo ' if s['user'] != 'root' else '') + 'sh -c ' + __import__('shlex').quote(cmd))}")


def start(fresh=False, **more):
    t = NOW.get("t")
    if t is None or fresh or not t.alive():
        if t:
            t.end()
        t = NOW["t"] = J(B, **more)
        t.read(until=lambda: len(re.findall(r"ONLINE", t.text())) and re.search(r"\b3/3\b", t.text()) is not None, most=40)
    return t


def part(t, title):
    """The box with this title, line by line."""
    lines = [ln.ljust(t.cols) for ln in t.lines()]
    for r, c in t.find(title):
        if r > 3 and "\u2502" in lines[r][:c]:
            left = lines[r].rindex("\u2502", 0, c)
            right = lines[r].index("\u2502", c)
            out = []
            for ln in lines[r + 1:]:
                if ln[left] != "\u2502":
                    return out
                out.append(ln[left + 1:right])
    raise AssertionError(f"no box {title}\n{t.text()}")


def numbers(t, title):
    """{the word above: the number under it} and everything else that is written in the box"""
    try:
        lines = part(t, title)
    except AssertionError:                          # the screen is just being drawn
        t.read(0.3, 2)
        lines = part(t, title)
    found = {}
    for a, b in zip(lines, lines[1:]):
        heads = [(m.start(), m.group(0)) for m in re.finditer(r"[A-Z][A-Z]+(?: [A-Z]+)*", a)]
        if heads and not re.search(r"[A-Z]{3}", b) and b.strip():
            for i, (c, w) in enumerate(heads):
                end = heads[i + 1][0] if i + 1 < len(heads) else len(b)
                found[w] = b[c:end].strip()
    for ln in lines:
        m = re.search(r"([\d-]+)\s+\u28b8\u2802\s+\u28bc\s+([\d-]+)", ln)
        if m:
            found["CPU"], found["MEM"] = m.groups()
        m = re.match(r"\s*(/\S*)\s+[\u2022\u00b7]+\s+(\d+)%", ln)
        if m:
            found[m[1]] = m[2]
        m = re.search(r"FIREWALL", ln)
        if m:
            found["FIREWALL"] = lines[lines.index(ln) + 1][m.start():].strip()
        m = re.search(r"(REQUESTS / MIN|VOLUME / MIN|AVG|IN|OUT) ?[\u2193\u2191]? ([\d.,]+)", ln)
        if m:
            found[m[1]] = m[2]
    return found


def view(t, name):
    """Click on a server in the box Machines."""
    t.home()
    r, c = [p for p in t.find(name) if p[0] > 15 and "\u2502" in t.lines()[p[0]]][0]
    t.mouse(r, c + 1, quiet=0.05, most=0.3)


def shows(t, name):
    return re.search(r"Home > " + re.escape(name) + r"\b", t.lines()[0]) is not None


def full(t, most=60):
    """Until nothing is unknown any more."""
    t.read(until=lambda: numbers(t, "FILES & STORAGE").get("FREE", "-") != "-" and numbers(t, "SECURITY").get("UPDATES", "-") != "-" and numbers(t, "PEOPLE & ACCESS").get("USERS", "-") != "-", most=most)
    t.read(0.5, 3)


@check(M, "Does the box Machines show this server and both added ones, and ONLINE 3/3?")
def _():
    servers(LIST)
    t = start(True)
    assert all(t.has(n) for n in ("web-01", "db-02", "vm-big")) and "3/3" in t.text(), t.text()
    return f"all online after {t.up:.1f} s and a few more"


for name in ("db-02", "vm-big"):
    def switch(name=name):
        t = start()
        began = time.monotonic()
        view(t, name)
        t.read(until=lambda: shows(t, name), most=5)
        took = time.monotonic() - began
        assert shows(t, name) and took < 1, (took, t.text())
        r, c = [p for p in t.find(name) if p[0] > 15][0]
        tone = t.colours(r, c)[0]
        assert tone[0] > 200 and tone[2] < 90, tone
        return f"{took:.2f} s"
    check(M, f"One click on {name}: do the boxes show that server within a second, with its name at the top and in orange in the list?")(switch)

    def direct(name):
        """What j++ shows when it is opened on that server itself."""
        key = "direct " + name
        if key not in NOW:
            s = next(x for x in LIST if x["name"] == name)
            u = J(B, cmd=["ssh", "-t", "-p", str(s["port"]), f"{s['user']}@{s['host']}", "sudo j++" if s["user"] != "root" else "j++"], wait=False)
            u.read(until=lambda: "MACHINES" in u.text(), most=60)
            full(u)
            u.read(3, 4)
            NOW[key] = {x: numbers(u, x) for x in TITLES}
            NOW[key + " text"] = u.text()
            u.end()
        return NOW[key]

    for title in TITLES[:6]:
        def same(name=name, title=title):
            want = direct(name)[title]
            t = start()
            if not shows(t, name):
                view(t, name)
            full(t)
            got = numbers(t, title)
            assert set(got) >= {k for k in want if k.isupper() and k not in ("VOLUME / MIN", "AVG", "REQUESTS / MIN", "IN", "OUT")}, (got, want)
            wrong = []
            for k, v in want.items():
                g = got.get(k, "-")
                if k in ("CPU", "IN", "OUT", "AVG", "REQUESTS / MIN", "VOLUME / MIN", "PING", "FAILED LOGINS", "UP", "LOGS"):       # these move all the time, or count this login
                    if (g == "-") != (v == "-"):
                        wrong.append((k, g, v))
                elif k in ("MEM", "DISK", "FREE"):
                    a, b = (float(re.sub(r"[^\d.]", "", x) or -1) for x in (g, v))
                    if abs(a - b) > max(6, 0.1 * b):
                        wrong.append((k, g, v))
                elif g != v:
                    wrong.append((k, g, v))
            assert not wrong, f"{wrong} (here, there itself)\n{t.text()}\n{NOW['direct ' + name + ' text']}"
            return ", ".join(f"{k} {v}" for k, v in got.items())
        check(M, f"{name}: does the box {title} show the same as j++ opened on {name} itself?")(same)


@check(M, "Are the numbers of the three servers really different ones, not copies of the first?")
def _():
    t = start()
    seen = {}
    for n in ("web-01", "db-02", "vm-big"):
        view(t, n)
        full(t)
        seen[n] = {x: numbers(t, x) for x in TITLES[:6]}
    a, c = seen["web-01"], seen["vm-big"]
    for k, x in (("MEM", "KEEP IT RUNNING"), ("USERS", "PEOPLE & ACCESS"), ("FREE", "FILES & STORAGE"), ("DISK", "KEEP IT RUNNING")):
        assert a[x].get(k) != c[x].get(k), (k, a[x], c[x])
    return str({n: (s["KEEP IT RUNNING"]["MEM"], s["PEOPLE & ACCESS"]["USERS"], s["FILES & STORAGE"]["FREE"]) for n, s in seen.items()})


@check(M, "Switched there and back 10 times quickly: does the right server always show in the end?")
def _():
    t = start()
    for i in range(10):
        view(t, ("db-02", "web-01")[i % 2])
    t.read(0.6, 3)
    assert shows(t, "web-01") and numbers(t, "PEOPLE & ACCESS")["USERS"] == str(len([x for x in d(B, "getent passwd").split("\n") if 1000 <= int(x.split(":")[2]) < 60000])), t.text()


@check(M, "Does the processor figure follow the other server: a program there uses 4 processors for 15 seconds?")
def _():
    t = start()
    view(t, "vm-big")
    full(t)
    before = int(numbers(t, "KEEP IT RUNNING").get("CPU", "0").replace("-", "0"))
    far("vm-big", "nohup sh -c 'for i in 1 2 3 4; do timeout 25 sh -c \"while :; do :; done\" & done; wait' >/dev/null 2>&1 &")
    began = time.monotonic()
    t.read(until=lambda: numbers(t, "KEEP IT RUNNING").get("CPU", "0").isdigit() and int(numbers(t, "KEEP IT RUNNING")["CPU"]) > 85, most=25)
    now, took = numbers(t, "KEEP IT RUNNING").get("CPU"), time.monotonic() - began
    assert now.isdigit() and int(now) > 85, (before, now, t.text())
    assert took < 15, took
    return f"{before} % -> {now} % after {took:.0f} s"


@check(M, "A person is added on the other server: does USERS count one more within 90 seconds, and one less after removing?")
def _():
    t = start()
    view(t, "db-02")
    full(t)
    was = int(numbers(t, "PEOPLE & ACCESS")["USERS"])
    far("db-02", "useradd -m qaextra")
    began = time.monotonic()
    t.read(until=lambda: numbers(t, "PEOPLE & ACCESS")["USERS"] == str(was + 1), most=100)
    took = time.monotonic() - began
    got = numbers(t, "PEOPLE & ACCESS")["USERS"]
    far("db-02", "userdel -r qaextra 2>/dev/null")
    t.read(until=lambda: numbers(t, "PEOPLE & ACCESS")["USERS"] == str(was), most=100)
    assert got == str(was + 1) and numbers(t, "PEOPLE & ACCESS")["USERS"] == str(was) and took < 90, (was, got, took)
    return f"after {took:.0f} s"


@check(M, "A new folder fills the disk of the other machine by 2 GB: do FREE and DISK change?")
def _():
    t = start()
    view(t, "vm-big")
    full(t)
    was = numbers(t, "FILES & STORAGE")["FREE"]
    far("vm-big", "fallocate -l 3G /var/qa.big")
    t.read(until=lambda: numbers(t, "FILES & STORAGE")["FREE"] != was, most=100)
    now = numbers(t, "FILES & STORAGE")["FREE"]
    far("vm-big", "rm -f /var/qa.big")
    assert now != was, t.text()
    return f"{was} -> {now}"


@check(M, "A service fails on the other server: does an alert show while its boxes are open?")
def _():
    t = start()
    view(t, "db-02")
    full(t)
    far("db-02", "printf '[Service]\\nExecStart=/bin/false\\n' > /etc/systemd/system/qabroken.service; systemctl daemon-reload; systemctl start qabroken; true")
    t.read(until=lambda: "alert" in t.lines()[0], most=100)
    got = "alert" in t.lines()[0]
    far("db-02", "systemctl reset-failed qabroken; rm -f /etc/systemd/system/qabroken.service; systemctl daemon-reload")
    assert got, t.text()


@check(M, "Does one click on this server's own name bring all boxes back to it?")
def _():
    t = start()
    view(t, "db-02")
    t.read(0.5, 2)
    view(t, "web-01")
    t.read(0.5, 2)
    assert shows(t, "web-01"), t.text()
    assert numbers(t, "PEOPLE & ACCESS")["USERS"] not in ("-", ""), t.text()


@check(M, "Does Esc on the home screen lead back to this server, too?")
def _():
    t = start()
    view(t, "db-02")
    t.read(0.5, 2)
    t.key("esc", quiet=0.4)
    assert shows(t, "web-01"), t.text()


@check(M, "Does a click on the server's name at the top offer all servers, and switch with one more click?")
def _():
    t = start()
    t.home()
    r, c = t.find("web-01")[0]
    assert r == 0
    t.mouse(0, c + 1)
    t.read(0.3, 2)
    assert t.has("Show which server?"), t.text()
    at = [p for p in t.find("db-02") if p[0] < 14][0]
    t.mouse(at[0], at[1] + 1)
    t.read(0.5, 3)
    assert shows(t, "db-02"), t.text()


@check(M, "USERS while another server is shown: does one click only choose the box, and a double click open j++ of THAT server, and lead back afterwards?")
def _():
    t = start()
    view(t, "db-02")
    full(t)
    r, c = t.find("USERS")[0]
    t.mouse(r, c + 1)
    time.sleep(0.65)
    t.read(0.2, 2)
    assert t.at_home() and not t.has("Open j++ on db-02"), t.text()          # one click only chooses the box
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 3)
    assert t.has("Open j++ on db-02"), t.text()
    t.click("Open j++ on db-02")
    if t.has("Open j++ on db-02") and not t.has("SERVER OVERVIEW"):
        t.click("Open j++ on db-02", count=2)
    t.read(until=lambda: shows(t, "db-02") and "1/1" in t.text() and "PEOPLE & ACCESS" in t.text() and numbers(t, "PEOPLE & ACCESS").get("USERS", "-") != "-", most=30)
    assert "1/1" in t.text(), t.text()
    t.key("esc", quiet=0.3)
    t.type("q")
    t.key("enter", quiet=0.5)
    t.read(0.6, 5)
    if t.has("Yes") or t.has("Y  "):
        t.key("y", quiet=0.5)
    t.read(until=lambda: "3/3" in t.text(), most=10)
    assert "3/3" in t.text(), t.text()


@check(M, "j++ of the other server is open and that server goes down: are you back on your own home screen within 40 seconds, with a reason in red?")
def _():
    t = start(True)
    view(t, "db-02")
    full(t)
    r, c = t.find("USERS")[0]
    t.mouse(r, c + 1)
    time.sleep(0.65)
    t.read(0.2, 2)
    assert t.at_home() and not t.has("Open j++ on db-02"), t.text()          # one click only chooses the box
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 3)
    t.click("Open j++ on db-02")
    if t.has("Open j++ on db-02") and not t.has("SERVER OVERVIEW"):
        t.click("Open j++ on db-02", count=2)
    t.read(until=lambda: "1/1" in t.text() and "PEOPLE & ACCESS" in t.text(), most=30)
    assert "1/1" in t.text(), t.text()
    subprocess.run(["docker", "pause", "h2"], check=True, capture_output=True)
    try:
        began = time.monotonic()
        t.read(until=lambda: t.has("connection to db-02 is gone"), most=60)
        took = time.monotonic() - began
        assert t.has("connection to db-02 is gone") and re.search(r"\b[23]/3\b", t.text()), t.text()
        tone = t.colours(*t.find("connection to db-02")[0])[0]
        assert tone[0] > 180 and tone[1] < 90, tone
        assert took < 40, took
    finally:
        subprocess.run(["docker", "unpause", "h2"], capture_output=True)
        NOW.pop("t").end()
    return f"{took:.0f} s"


@check(M, "The other server goes down: is it shown in red as away, with a reason instead of old numbers, within 60 seconds?")
def _():
    t = start()
    view(t, "db-02")
    full(t)
    subprocess.run(["docker", "pause", "h2"], check=True, capture_output=True)
    try:
        began = time.monotonic()
        t.read(until=lambda: "2/3" in t.text(), most=90)
        took = time.monotonic() - began
        text = t.text()
        assert "2/3" in text, text
        r, c = [p for p in t.find("db-02") if p[0] > 15][0]
        tone = t.colours(r, c - 2)[0]
        assert tone[0] > 180 and tone[1] < 90, tone
        assert numbers(t, "KEEP IT RUNNING").get("CPU", "-") == "-" or re.search("answer|reach|away", text), text
        assert took < 60, took
    finally:
        subprocess.run(["docker", "unpause", "h2"], capture_output=True)
    return f"{took:.0f} s"


@check(M, "It is back: does it come back by itself, without opening j++ again?")
def _():
    t = start()
    began = time.monotonic()
    t.read(until=lambda: "3/3" in t.text(), most=120)
    assert "3/3" in t.text(), t.text()
    view(t, "db-02")
    full(t)
    assert numbers(t, "PEOPLE & ACCESS")["USERS"] != "-", t.text()
    return f"{time.monotonic() - began:.0f} s"


@check(M, "Does the home screen stay quick (a click in under half a second) while another server doesn't answer?")
def _():
    servers(LIST + [{"name": "ghost", "host": "10.255.255.1", "user": "root", "port": 22, "groups": []}])
    t = start(True)
    t.read(1, 3)
    began = time.monotonic()
    r, c = t.find("USERS")[0]
    t.mouse(r, c + 1, quiet=0.02, most=0.05)
    t.read(until=lambda: bool(t.crumbs()), most=5)
    took = time.monotonic() - began
    assert took < 0.5, took
    return f"{took:.2f} s"


@check(M, "Can a server be added with the form, and is it in the box at once, without opening j++ again?")
def _():
    servers(LIST[1:])
    t = NOW["t"] = J(B)
    t.type("add a server")
    t.key("enter", quiet=0.5)
    if t.has("The best one is on top"):
        t.key("enter", quiet=0.5)
    for _ in range(12):
        text = t.text()
        if t.at_home() or "Are you sure" in text:
            break
        low = "\n".join(t.lines()[4:30])
        if re.search(r"(?i)\u25ba\s*(address|its address|name or address)", low):
            t.type(SECOND)
        elif re.search(r"(?i)\u25ba\s*(login|user)", low):
            t.key(*["backspace"] * 12)
            t.type("root")
        elif re.search(r"(?i)\u25ba\s*(name)", low):
            t.key(*["backspace"] * 20)
            t.type("db-02")
        t.key("enter", quiet=0.4)
    if "Are you sure" in t.text():
        t.key("y", quiet=0.5)
    t.read(1, 15)
    text = t.text()
    t.home()
    t.read(until=lambda: "3/3" in t.text(), most=20)
    assert "3/3" in t.text() and t.has("db-02"), (text, t.text())


@check(M, "Does a right click on a server in the box offer what can be done with it, like removing it from the list?")
def _():
    t = NOW["t"]
    t.home()
    r, c = [p for p in t.find("db-02") if p[0] > 15][0]
    t.mouse(r, c + 1, 2)
    t.read(0.3, 2)
    assert re.search(r"(?i)remove|take it out", t.text()) and re.search(r"(?i)log in|open", t.text()), t.text()
    t.key("esc", quiet=0.3)


@check(M, "Taken out of the list: does it leave the box at once?")
def _():
    t = NOW["t"]
    t.home()
    t.type("remove server db-02")
    t.key("enter", quiet=0.5)
    for _ in range(6):
        if "Are you sure" in t.text():
            t.key("y", quiet=0.6)
            break
        t.key("enter", quiet=0.4)
    t.home()
    t.read(1, 4)
    assert not [p for p in t.find("db-02") if p[0] > 15], t.text()
    assert "2/2" in t.text(), t.text()


@check(M, "With 9 servers: does the box keep its shape, with the chosen one in it, and '... more' in a row of its own, with a double click that leads to all?")
def _():
    servers(LIST + [{"name": f"web-{n:02}-with-a-long-name", "host": SECOND, "user": "root", "port": 22, "groups": []} for n in range(2, 14)])
    t = start(True)
    t.read(until=lambda: "15/15" in t.text(), most=40)
    boxes_ok(t)
    assert re.search(r"\d+ more", "\n".join(part(t, "MACHINES"))), t.text()
    r, c = [p for p in t.find("more >") if p[0] > 15][0]
    assert "web-" not in t.lines()[r][c - 4:c + 16], t.text()              # not on top of a server
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 4)
    assert t.crumbs()[-1:] == ["Many servers"], t.text()
    t.click("All servers", count=2)
    t.read(0.5, 4)
    assert "web-13" in t.text(), t.text()


@check(M, "In a window of 80 x 24: can another server be chosen with one click, too?")
def _():
    servers(LIST)
    t = start(True, size=(80, 24))
    t.read(until=lambda: "3/3" in t.text() or "db-02" in t.text(), most=30)
    at = [p for p in t.find("db-02") if p[0] > 2]
    if not at:
        t.type("open machines")
        t.key("enter", quiet=0.4)
        at = [p for p in t.find("db-02") if p[0] > 2]
    assert at, t.text()
    t.mouse(at[0][0], at[0][1] + 1)
    t.read(0.5, 3)
    boxes_ok(t)
    assert "db-02" in t.lines()[0], t.text()


@check(M, "Does somebody without admin rights see this server only as far as allowed, without an error message?")
def _():
    t = start(True, who="person2") if d(B, "id person2 >/dev/null 2>&1 && echo yes") == "yes" else start(True, who="jo")
    t.read(1, 5)
    assert "went wrong" not in t.text() and "Traceback" not in t.text(), t.text()
    NOW.pop("t").end()


if __name__ == "__main__":
    run("machines", sys.argv[2] if len(sys.argv) > 2 else "")
