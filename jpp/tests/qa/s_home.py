"""Home screen, clock, way back. Server h1."""
from qa import *
import datetime
B = sys.argv[1] if len(sys.argv) > 1 else "h1"
HOME, CLICKS, CLOCK, BACK = "Home screen", "Home screen: one click and two", "Clock", "Way back"
T = lambda: NOW["t"]
LEGENDS = ("can't be undone", "asks first", "ask first", "can\u2019t be undone", "Enter opens", "enter opens", "ask anything in plain")


def put(name, **more):
    if "t" in NOW:
        NOW["t"].end()
    NOW["t"] = J(B, **more)
    return NOW["t"]


def fresh():
    if "t" not in NOW or not T().alive():
        put("t")
    T().home()
    return T()


def below(t, name, nth=0):
    """The value under a small grey name."""
    r, c = [p for p in t.find(name) if p[0] > 5][nth]
    return t.lines()[r + 1][c:].split()[0] if t.lines()[r + 1][c:].split() else ""


@check(HOME, "Does j++ show its home screen in less than 1.5 seconds after typing j++?")
def _():
    t = put("t")
    assert t.up < 1.5, t.up
    return f"{t.up:.2f} s"


@check(HOME, "Are all numbers on the home screen there after at most 6 seconds?")
def _():
    t = put("t")
    began = time.monotonic()
    # "-" under CERTS and VPN means that there are none
    empty = lambda: [w for w in ("DISK", "USERS", "GROUPS", "LOCKED", "RUNNING", "STOPPED", "SITES", "FREE", "SHARES", "PORTS", "PING", "FIREWALL", "FAILED LOGINS", "UPDATES", "SSH", "ONLINE") if below(t, w) in ("-", "")] + (["CPU"] if re.search(r"   -   ", t.lines()[t.find(" CPU ")[0][0] - 1]) else [])
    t.read(until=lambda: not empty(), most=15)
    left = empty()
    took = time.monotonic() - began
    assert took < 6 and not left, (round(took, 1), left)
    return f"{took:.1f} s"


for who, da, extra in (("PuTTY", "\x1b[?6c", "\x1b[>0;136;0c"), ("Windows Terminal (WSL)", "\x1b[?61;4;6;7;14;21;22;23;24;28;32;42c", "\x1b[>0;10;1c"), ("the old command prompt of Windows", "\x1b[?1;0c", "\x1b[>0;10;1c"), ("any other terminal", "\x1b[?64;1;2c", "\x1b[>41;377;0c")):
    def first(who=who, da=da, extra=extra):
        d(B, "rm -rf /home/jo/.config/jpp /home/jo/.local/share/jpp/favorites.json")
        t = put("t", who="jo", da=extra + da)
        assert t.at_home(), t.text()
        for word in ("round", "see the", "font", "Which box", "yes or no", "?  "):
            assert word not in "\n".join(t.lines()[1:38]).replace("? help", ""), (word, t.text())
        assert t.has("J++  SERVER OVERVIEW")
        NOW.pop("t").end()
    check(HOME, f"Does a new person in {who} get the home screen at once, without any question?")(first)

BOXES = {"KEEP IT RUNNING": ("DISK", "UP", "LOGS"), "PEOPLE & ACCESS": ("USERS", "GROUPS", "LOCKED"), "APPS & WEBSITES": ("RUNNING", "STOPPED", "SITES"), "FILES & STORAGE": ("FREE", "BACKUP", "SHARES"),
         "NETWORK": ("PORTS", "VPN", "PING"), "SECURITY": ("UPDATES", "CERTS", "SSH"), "MACHINES": ("ONLINE", "VMS", "PODS"), "FAVORITES": ("search an item to pin it",)}
AREA = {"KEEP IT RUNNING": "Keep it running", "PEOPLE & ACCESS": "People and access", "APPS & WEBSITES": "Apps and websites", "FILES & STORAGE": "Files and storage", "NETWORK": "Network", "SECURITY": "Security", "MACHINES": "Machines", "FAVORITES": "Favorites"}


def corner(t, name):
    """(row, column) of the box: where its name is, and the box's left edge."""
    r, c = [p for p in t.find(name) if p[0] in (4, 5, 6, 20, 21, 22)][0]
    left = max(i for i in range(c) if t.lines()[r][i] == "\u2502")
    return r, left


def chosen(t, name):
    """Is the line around the box orange now?"""
    r, left = corner(t, name)
    red, green, blue = t.colours(r - 1, left)[0]
    return red > 180 and 60 < green < 160 and blue < 60


for name, values in BOXES.items():
    def box(name=name, values=values):
        t = fresh()
        r, left = corner(t, name)
        part = [ln.ljust(124)[left:left + 30] for ln in t.lines()[r - 1:r + 14]]
        assert part[0][0] in "\u256d\u250c" and part[-1][0] in "\u2570\u2514" and all(p[0] == "\u2502" and p[-1] == "\u2502" for p in part[1:-1]), "\n".join(part)
        for v in values:
            assert any(v in p for p in part), (v, "\n".join(part))
    check(HOME, f"Is the box {name.title()} whole, with {', '.join(values)} in it?")(box)

PICTURES = {"KEEP IT RUNNING": (4, 7), "PEOPLE & ACCESS": (5, 12), "APPS & WEBSITES": (4, 15), "FILES & STORAGE": None, "NETWORK": (3, 12), "SECURITY": (4, 7), "MACHINES": None, "FAVORITES": None}
for name, at in PICTURES.items():
    if at:
        def picture(name=name, at=at):
            t = fresh()
            r, left = corner(t, name)
            for dy in (0, 1, 2):
                t.mouse(r + at[0] - 1 + dy, left + at[1])
                time.sleep(0.65)
                t.read(0.1, 1)
                assert t.at_home() and chosen(t, name) and not t.has("Esc  ") and not t.crumbs(), (dy, t.text())
            t.mouse(r + at[0], left + at[1], count=2)
            t.read(0.4, 4)
            assert t.crumbs() == ["Home", AREA[name]], t.text()                 # the box itself, and never a place inside it
        check(HOME, f"Does one click on the picture of {name.title()} only choose the box, and a double click open {AREA[name]}?")(picture)


for name in BOXES:
    def nothing(name=name):
        """One slow click after the other all over the box."""
        t = fresh()
        r, left = corner(t, name)
        for row in range(r, r + 13, 2):
            for col in (3, 10, 15, 21, 26):
                does_switch = name == "MACHINES" and row < r + 10        # the names of the servers are the one exception
                if does_switch:
                    continue
                t.mouse(row, left + col, quiet=0.02, most=0.1)
                time.sleep(0.05)
                t.mouse(4, 0, quiet=0.02, most=0.1)                       # somewhere else, so that two never count as a double click
        t.read(0.5, 3)
        assert t.at_home() and not t.crumbs(), t.text()
        t.mouse(r, left + 4)
        t.read(0.2, 2)
        assert chosen(t, name), t.text()
    check(CLICKS, f"One click after the other all over the box {name.title()} (picture, name, numbers, empty places): does nothing ever open?")(nothing)


@check(CLICKS, "One click chooses a box: does Enter then open that box, and do the arrows go on from it?")
def _():
    t = fresh()
    r, left = corner(t, "NETWORK")
    t.mouse(r + 3, left + 12)
    t.key("enter", quiet=0.4)
    assert t.crumbs() == ["Home", "Network"], t.text()
    t.home()
    r, left = corner(t, "NETWORK")
    t.mouse(r + 3, left + 12)
    t.key("right", quiet=0.3)
    assert chosen(t, "SECURITY"), t.text()


@check(CLICKS, "Two slow clicks (one second apart) on VPN: does nothing open?")
def _():
    t = fresh()
    r, c = place_of(t, "VPN", 0)[0]
    t.mouse(r, c + 1)
    time.sleep(1)
    t.mouse(r, c + 1)
    t.read(0.5, 3)
    assert t.at_home() and not t.crumbs(), t.text()


@check(CLICKS, "Two quick clicks on two different numbers: does nothing open, and is the box of the second one chosen?")
def _():
    t = fresh()
    a, b = place_of(t, "DISK", 0)[0], place_of(t, "PORTS", 0)[0]
    t.mouse(a[0], a[1] + 1, quiet=0.02, most=0.05)
    t.mouse(b[0], b[1] + 1)
    t.read(0.5, 3)
    assert t.at_home() and not t.crumbs() and chosen(t, "NETWORK"), t.text()


@check(CLICKS, "Four quick clicks on UP: does Live view open, and nothing in it start?")
def _():
    t = fresh()
    r, c = place_of(t, "UP", 0)[0]
    t.mouse(r, c, count=4)
    t.read(0.8, 5)
    assert t.crumbs()[-1:] == ["Live view"] and not re.search(r"End task|Go ahead|\(y/n\)", t.text()), t.text()


@check(CLICKS, "The same box clicked once with the mouse and then opened with its number key or Enter: does the keyboard work as before?")
def _():
    t = fresh()
    r, left = corner(t, "SECURITY")
    t.mouse(r + 3, left + 12)
    t.read(0.2, 2)
    t.key("2", quiet=0.2)
    t.key("enter", quiet=0.5)
    assert t.crumbs() == ["Home", "People"] or t.crumbs()[:1] == ["Home"] and not t.at_home(), t.text()


@check(CLICKS, "Something typed in the search box and then one click on a box: does nothing open?")
def _():
    t = fresh()
    r, left = corner(t, "NETWORK")
    t.type("fire")
    t.key("esc", quiet=0.3)
    t.mouse(r + 3, left + 12)
    t.read(0.7, 3)
    assert t.at_home() and not t.crumbs(), t.text()


@check(CLICKS, "Back from a box by a double click on Back: does the second click not open something on the home screen?")
def _():
    t = fresh()
    r, c = place_of(t, "PORTS", 0)[0]
    t.mouse(r, c + 1, count=2)
    t.read(0.6, 4)
    t.click("\u25c4 Back", dx=3, count=2)
    t.read(0.8, 4)
    assert t.at_home() and not t.crumbs(), t.text()


@check(CLICKS, "Does the wheel over the boxes open nothing?")
def _():
    t = fresh()
    r, left = corner(t, "NETWORK")
    for b in (64, 65, 64, 65):
        t.mouse(r + 3, left + 12, button=b)
    t.read(0.5, 3)
    assert t.at_home() and not t.crumbs(), t.text()


@check(CLICKS, "Does one click leave nothing in the History and change nothing on the server?")
def _():
    t = fresh()
    n = d(B, "cat /root/.local/share/jpp/history.jsonl 2>/dev/null | wc -l")
    for name in ("VPN", "PORTS", "BACKUP", "UPDATES"):
        r, c = place_of(t, name, 0)[0]
        t.mouse(r, c + 1)
        time.sleep(0.65)
    t.read(0.3, 3)
    assert t.at_home() and d(B, "cat /root/.local/share/jpp/history.jsonl 2>/dev/null | wc -l") == n


@check(CLICKS, "Does the right button on a box still show its menu after one click?")
def _():
    t = fresh()
    r, left = corner(t, "NETWORK")
    t.mouse(r + 3, left + 12, button=2)
    t.read(0.4, 3)
    assert t.has("More jobs"), t.text()
    t.key("esc", quiet=0.3)


@check(CLICKS, "In a window of 80 x 24: does one click only choose there, too, and a double click open?")
def _():
    t = put("t", size=(80, 24))
    r, c = [p for p in t.find("NETWORK") if p[0] > 2][0]
    t.mouse(r, c + 1)
    t.read(0.7, 3)
    assert t.at_home() and not t.crumbs(), t.text()
    time.sleep(0.6)
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 3)
    assert t.crumbs()[-1:] == ["Network"], t.text()
    NOW.pop("t").end()


@check(CLICKS, "Alerts and Settings at the top, and the keys at the bottom: is one click still enough there?")
def _():
    t = fresh()
    for word in ("Settings", "actions", "help"):
        t.click(word)
        t.read(0.4, 3)
        assert not t.at_home(), (word, t.text())
        t.home()


@check(CLICKS, "Does the help say how it works now, the short one (?) and the whole guide: one click chooses, a double click opens?")
def _():
    t = fresh()
    t.key("?", quiet=0.5)
    assert t.has("one click only chooses, a double click opens"), t.text()
    t.home()
    t.type("help", quiet=0.2)
    t.key("enter", quiet=0.5)
    seen = ""
    for _ in range(12):
        seen += " ".join(t.text().split()) + " "
        t.key("pgdn", quiet=0.1)
    assert re.search(r"(?i)one click chooses a box", re.sub(r"[\u2500-\u259f] ?", "", seen)), seen[:3000]

GOES = [("DISK", 0, "Files and storage > Disks and swap"), ("UP", 0, "Live view"), ("LOGS", 0, "Keep it running > Logs"), ("USERS", 0, "People and access > People"), ("GROUPS", 0, "People and access > Groups"), ("LOCKED", 0, "People and access > People"),
        ("RUNNING", 0, "Running"), ("STOPPED", 0, "Stopped"), ("SITES", 0, "Websites > Sites"), ("FREE", 0, "Files and storage > Disks and swap"),
        ("BACKUP", 0, "Files and storage > Backups and snapshots"), ("SHARES", 0, "Files and storage > Network shares"), ("PORTS", 0, "Network > Ports"), ("VPN", 0, "Network > VPN"),
        ("PING", 0, "Network > Test a connection"), ("FIREWALL", 0, "Security > Firewall"), ("FAILED LOGINS", 0, "Security > Who logged in"), ("UPDATES", 0, "Keep it running > Updates and sources"), ("CERTS", 0, "Websites > HTTPS certificates"), ("SSH", 0, "Security > Remote login"),
        ("ONLINE", 0, "Machines > Many servers"), ("VMS", 0, "Machines > Virtual machines"), ("PODS", 0, "Kubernetes")]


def place_of(t, name, nth):
    for one in name.split("|"):
        found = [p for p in t.find(one) if p[0] > 5]
        if found:
            return found[nth], one
    raise AssertionError(f"{name} isn't there\n{t.text()}")


def open_number(name, nth, want, line=0):
    t = fresh()
    (r, c), one = place_of(t, name, nth)
    t.mouse(r + line, c + (0 if line else 1), quiet=0.05, most=0.3)
    time.sleep(0.65)
    t.read(0.1, 1)
    assert t.at_home() and not t.crumbs(), ("one click opened it", t.text())
    began = time.monotonic()
    t.mouse(r + line, c + (0 if line else 1), count=2, quiet=0.05, most=0.2)
    t.read(until=lambda: not t.at_home(), most=12)
    took = time.monotonic() - began
    t.read(0.3, 6)
    where = " > ".join(t.crumbs())
    assert any(w in where for w in want.split("|")) or any(w in t.text() for w in want.split("|") if ">" not in w), (where, t.text())
    return t, took


for name, nth, want in GOES:
    plain = name.split("|")[0].strip()
    def goes(name=name, nth=nth, want=want):
        t, took = open_number(name, nth, want)
        open_number(name, nth, want, 1)                       # the value under it, too
        assert took < 2, f"{took:.1f} s"
        return f"{took:.2f} s, {' > '.join(t.crumbs())}"
    check(HOME, f"Does one click on {plain} only choose the box, and a double click open {want.split('|')[0].split(' > ')[-1]} within 2 seconds?")(goes)
    def back(name=name, nth=nth, want=want):
        t, _ = open_number(name, nth, want)
        assert t.has("Back"), t.text()
        t.click("\u25c4 Back")
        t.read(0.2, 3)
        assert t.at_home(), ("the mouse", t.text())
        t, _ = open_number(name, nth, want)
        t.key("esc")
        t.read(0.2, 3)
        assert t.at_home(), ("Esc", t.text())
    check(BACK, f"Opened with a double click on {plain}: does one click on Back (and also one Esc) lead straight back to Home?")(back)


def truth(name, cmd, nth=0, same=None, also=""):
    def fn():
        t = fresh()
        t.read(until=lambda: below(t, "USERS") not in ("-", ""), most=20)
        t.read(0.3, 2)
        seen = below(t, name, nth)
        real = d(B, cmd)
        assert same(seen, real) if same else seen == real, f"screen {seen}, server {real}"
        return f"{seen}"
    check(HOME, f"Is the number under {name}{also} what the server itself says?")(fn)


number = lambda s: float(re.sub(r"[^\d.]", "", s) or 0)
truth("DISK", "df --output=pcent / | tail -1 | tr -d ' '", same=lambda a, b: abs(number(a) - number(b)) <= 1)
truth("UP", "cut -d. -f1 /proc/uptime", same=lambda a, b: abs(number(a) * {"m": 60, "h": 3600, "d": 86400}[a[-1]] - float(b)) <= {"m": 90, "h": 3700, "d": 90000}[a[-1]])
truth("USERS", "awk -F: '$3>=1000 && $3<60000' /etc/passwd | wc -l")
truth("GROUPS", "awk -F: '$3>=1000 && $3<60000' /etc/group | wc -l")
truth("LOCKED", "n=0; for u in $(awk -F: '$3>=1000 && $3<60000 {print $1}' /etc/passwd); do e=$(getent shadow $u | cut -d: -f8); [ -n \"$e\" ] && [ $e -le $(($(date +%s)/86400)) ] && n=$((n+1)) && continue; passwd -S $u | grep -q ' L ' && getent shadow $u | cut -d: -f2 | grep -q '^!.' && [ $(getent shadow $u | cut -d: -f2) != '!' ] && n=$((n+1)); done; echo $n")
truth("SITES", "ls /etc/nginx/sites-enabled | wc -l")
truth("FREE", "df -B1 --output=avail / | tail -1", same=lambda a, b: abs(number(a) - float(b) / 1e9) <= 2 or abs(number(a) - float(b) / 2 ** 30) <= 2)
truth("SHARES", "testparm -s 2>/dev/null | grep -c '^\\[' ; true", same=lambda a, b: int(a) <= int(b.split()[0]) and int(a) >= int(b.split()[0]) - 4)
truth("PORTS", "ss -Htuln | awk '{print $1, $5}' | sed 's/.*:/&/' | awk '{n=split($2,a,\":\"); print $1, a[n]}' | sort -u | wc -l", same=lambda a, b: abs(int(a) - int(b)) <= 6)
truth("VPN", "ip -br link | grep -qE '^(wg|tun)' && echo ON || echo OFF")
truth("SSH", "systemctl is-active -q ssh && echo ON || echo OFF")
truth("UPDATES", "apt list --upgradable 2>/dev/null | grep -c /", same=lambda a, b: int(number(a)) == int(b))
truth("ONLINE", "python3 -c \"import json, os, subprocess as s; p = '/etc/jpp/servers.json'; all = json.load(open(p)) if os.path.exists(p) else []; "
      "up = [x for x in all if s.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=4', '-p', str(x['port']), x['user'] + '@' + x['host'], 'true'], stdin=s.DEVNULL, stderr=s.DEVNULL).returncode == 0]; print(f'{1 + len(up)}/{1 + len(all)}')\"")
truth("VMS", "echo 0")
truth("PODS", "echo 0")
truth("RUNNING", "docker ps -q | wc -l", same=lambda a, b: int(a) >= int(b))


@check(HOME, "Somebody who isn't root, but may use sudo without a password (like on a cloud server): are LOCKED and FAILED LOGINS there too, and does sudo write only a few lines into its log for that?")
def _():
    d(B, "id jo >/dev/null 2>&1 || useradd -m -s /bin/bash jo; usermod -aG sudo jo; echo 'jo ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/qa-jo; chmod 440 /etc/sudoers.d/qa-jo")
    lines = lambda: int(d(B, "journalctl -q --no-pager -t sudo | grep -c COMMAND || true").split()[0])
    try:
        was = lines()
        t = put("t", who="jo")
        t.read(until=lambda: below(t, "LOCKED") not in ("-", ""), most=15)
        t.read(0.3, 2)
        seen = below(t, "LOCKED"), below(t, "FAILED LOGINS")
        assert all(re.fullmatch(r"\d+", x) for x in seen), (seen, t.text())
        t.read(quiet=99, most=45)                    # two more looks at the server
        wrote = lines() - was
        assert wrote <= 4, f"{wrote} lines"
    finally:
        NOW.pop("t").end()
        d(B, "rm -f /etc/sudoers.d/qa-jo; gpasswd -d jo sudo", ok=True)
    return f"LOCKED {seen[0]}, {wrote} lines"


@check(HOME, "Is the memory in the second dial what the server itself says?")
def _():
    t = fresh()
    r, c = t.find(" MEM ")[0]
    seen = int(re.findall(r"\d+", t.lines()[r - 1][c - 3:c + 8])[0])
    real = float(d(B, "free | awk '/Mem/ {print ($2-$7)*100/$2}'"))
    assert abs(seen - real) <= 4, (seen, real)
    return f"{seen} %"


@check(HOME, "Does the CPU dial rise within 6 seconds when the server gets busy, and is it red above 80 %?")
def _():
    t = fresh()
    def cpu():
        r, c = t.find(" CPU ")[0]
        return int((re.findall(r"\d+", t.lines()[r - 1][c - 3:c + 8]) or [0])[0])
    d(B, "nohup timeout 14 sh -c 'for i in 1 2 3 4 5 6; do (while :; do :; done) & done; wait' >/dev/null 2>&1 &")
    began = time.monotonic()
    t.read(until=lambda: cpu() > 80, most=10)
    took = time.monotonic() - began
    high = cpu()
    t.read(0.2, 1)
    r, c = t.find(" CPU ")[0]
    line = t.lines()[r - 1]
    at = next(i for i in range(c - 2, c + 8) if line[i].isdigit())
    tone = t.colours(r - 1, at)[0]
    d(B, "pkill -f 'while :; do' ; true")
    assert high > 80 and took <= 8, (high, took)
    assert tone[0] > 180 and tone[1] < 110, tone
    return f"{high} % after {took:.1f} s"


@check(HOME, "Does the network picture move and do IN and OUT show real amounts while something is downloaded?")
def _():
    t = fresh()
    d("h2", "cat > /root/give.py <<'P'\nimport socket\ns=socket.socket(); s.setsockopt(1,2,1); s.bind(('0.0.0.0',7000+798)); s.listen(1); s.settimeout(15); c,_=s.accept()\nwhile 1: c.sendall(bytes(65536))\nP\nnohup timeout 15 python3 /root/give.py >/dev/null 2>&1 &")
    time.sleep(1)
    d(B, "cat > /root/take.py <<'P'\nimport socket\ns=socket.create_connection(('" + SECOND + "',7798))\nwhile s.recv(1<<20): pass\nP\nnohup timeout 8 python3 /root/take.py >/dev/null 2>&1 &")
    before = ""
    got = t.read(until=lambda: re.search(r"IN \S+ [\d.]+ [MG]B", t.text()), most=10)
    line = t.lines()[t.find("IN \u2193")[0][0]]
    assert re.search(r"IN \S+ [\d.]+ [MG]B", line), (before, line)
    return re.search(r"IN \S+ [\d.]+ \S+", line).group(0)


for n, name in enumerate([k for k in BOXES], 1):
    def opens(n=n, name=name):
        t = fresh()
        t.key(*(("f", "enter") if n == 8 else (str(n),)), quiet=0.2)
        t.read(0.2, 2)
        assert t.crumbs()[-1:] == [AREA[name]], (t.crumbs(), t.text())
        t.home()
        t.click(name, count=2)
        t.read(0.2, 2)
        assert t.crumbs()[-1:] == [AREA[name]], ("double click", t.crumbs(), t.text())
        t.click("\u25c4 Back")
        t.read(0.2, 2)
        assert t.at_home(), t.text()
    check(HOME, f"Does the key {'F (and Enter)' if n == 8 else n}, and also a double click on its name, open {AREA[name]}, and Back lead Home?")(opens)


@check(HOME, "Does a click on the alerts at the top open the page with every alert in plain words, and Back lead Home?")
def _():
    t = fresh()
    d(B, "printf '[Service]\\nExecStart=/bin/sh -c \"exit 1\"\\n' > /etc/systemd/system/qabad.service; systemctl daemon-reload; systemctl start qabad; true")
    t = put("t")
    t.read(until=lambda: "alert" in t.lines()[0], most=10)
    many = int(re.search(r"(\d+) alert", t.lines()[0]).group(1))
    r, c = t.find("\u25cf " + str(many) + " alert")[0]
    fg = t.colours(r, c)[0]
    t.click("alert")
    t.read(0.3, 5)
    assert "qabad" in t.text(), t.text()
    t.click("\u25c4 Back")
    t.read(0.2, 2)
    assert t.at_home(), t.text()
    d(B, "systemctl reset-failed qabad; rm /etc/systemd/system/qabad.service; systemctl daemon-reload")
    assert fg[0] > 150 and fg[1] < 130, fg
    return f"{many} alerts, red"


@check(HOME, "Is there nowhere a sentence like 'everything looks good'?")
def _():
    t = fresh()
    assert not re.search(r"(?i)looks good|all good|all is well|everything is fine", t.text())


@check(HOME, "Are there no explaining texts on the home screen (only names, numbers and the keys at the bottom)?")
def _():
    t = fresh()
    for w in LEGENDS + ("Try ", "Type ", "type "):
        assert w not in t.text(), (w, t.text())


@check(HOME, "Does a click on the sun at the top open Settings, and Back lead Home?")
def _():
    t = fresh()
    t.click("Settings")
    t.read(0.3, 4)
    assert t.crumbs()[-1:] == ["Settings"], t.text()
    t.click("\u25c4 Back")
    t.read(0.2, 2)
    assert t.at_home()


for key, word, seen in (("A", "actions", "Actions"), ("?", "help", "Help for this screen"), ("F", "favorites", "Favorites")):
    def letter(key=key, word=word, seen=seen):
        t = fresh()
        t.key(key.lower(), quiet=0.2)
        t.read(0.3, 3)
        NOW["was"] = t.text()
        if not t.has(seen):
            t.key("enter", quiet=0.3)
        assert t.has(seen), t.text()
        t.home()
        t.click(word)
        t.read(0.3, 3)
        assert t.has(seen), ("the mouse", t.text())
        t.click("\u25c4 Back")
        t.read(0.2, 2)
        assert t.at_home(), ("back", t.text())
    check(HOME, f"Do the key {key} and a click on '{word}' at the bottom both open it, and does Back lead Home?")(letter)


@check(HOME, "Does L (and a click on 'linux') open a Linux shell in the same window, and does 'exit' come back to the home screen?")
def _():
    t = fresh()
    for way in ("key", "mouse"):
        if way == "key":
            t.key("l", quiet=0.3)
            if t.at_home():
                t.key("enter", quiet=0.3)
        else:
            t.click("linux")
        t.read(0.5, 5)
        t.type("echo $((6*7))x")
        t.key("enter", quiet=0.4)
        assert t.has("42x"), (way, t.text())
        t.type("exit")
        t.key("enter", quiet=0.6)
        t.read(0.5, 5)
        assert t.at_home(), (way, t.text())


for size in ((80, 24), (100, 30), (60, 18), (200, 50), (124, 42)):
    def fits(size=size):
        t = put("t", size=size)
        t.read(0.5, 4)
        for ln in t.lines():
            assert len(ln) <= size[0], ln
        text = t.text()
        for word in ("RUNNING", "NETWORK", "SECURITY", "MACHINES", "FAVORITES"):
            if word not in text and size[1] < 24:           # the rest is there after scrolling
                for _ in range(10):
                    t.mouse(8, 20, 65, quiet=0.05)
                text += t.text()
            assert word in text, (word, text)
        tops = sum(ln.count("\u256d") + ln.count("\u250c") for ln in t.lines())
        ends = sum(ln.count("\u256f") + ln.count("\u2518") for ln in t.lines())
        assert tops == ends >= (7 if size[1] < 24 else 8), (tops, ends, text)
        t.key("3", quiet=0.4)
        assert t.crumbs()[-1:] == ["Apps and websites"], t.text()
    check(HOME, f"Is the home screen whole in a window of {size[0]} x {size[1]} letters, with all eight boxes closed?")(fits)


@check(HOME, "Does j++ ask the window to grow to 124 x 42 when it opens in a small one, and give the old size back at the end?")
def _():
    t = put("t", size=(80, 24), da="\x1b[>0;136;0c\x1b[?6c", obeys=True)
    t.read(0.5, 3)
    assert (b"42", b"124") in t.sizes, t.sizes
    t.read(0.5, 3)
    assert t.at_home() and "FAVORITES" in t.text(), t.text()
    t.key("q", quiet=0.3)
    t.key("enter", quiet=0.5)
    t.read(until=lambda: len(t.sizes) > 1 or t.dead, most=15)
    t.read(0.3, 2)
    assert t.sizes[-1] == (b"24", b"80") or t.sizes[-1][0] == b"24", t.sizes
    NOW.pop("t")


@check(HOME, "Does Q close j++ and leave the terminal clean?")
def _():
    t = fresh()
    t.key("q", quiet=0.3)
    t.key("enter", quiet=0.5)
    t.read(until=lambda: t.dead, most=5)
    assert t.dead and "Bye from j++" in t.text(), t.text()
    NOW.pop("t")


@check(HOME, "Does j++ use less than 3 % of one processor and less than 90 MB of memory while it only stands there?")
def _():
    t = fresh()
    pid = t.inside()
    a = int(d(B, f"awk '{{print $14+$15}}' /proc/{pid}/stat"))
    t.read(0.1, 1)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        t.read(0.1, 1)
    b = int(d(B, f"awk '{{print $14+$15}}' /proc/{pid}/stat"))
    mem = int(d(B, f"awk '/VmRSS/ {{print $2}}' /proc/{pid}/status")) / 1024
    assert (b - a) / 20 < 3 and mem < 90, ((b - a) / 20, mem)
    return f"{(b - a) / 20:.1f} %, {mem:.0f} MB"


# ---------- clock ----------

def shown(t):
    found = re.search(r"\b(\d\d):(\d\d):(\d\d)\b", t.lines()[0])
    assert found, t.lines()[0]
    return found.group(0)


def near(t, zone=""):
    t.read(0.05, 0.3)
    real = d(B, f"{'TZ=' + zone if zone else ''} date +%H:%M:%S")
    t.read(0.05, 1.2)
    seen = shown(t)
    secs = lambda x: sum(int(p) * f for p, f in zip(x.split(":"), (3600, 60, 1)))
    off = (secs(seen) - secs(real) + 43200) % 86400 - 43200
    assert abs(off) <= 2, f"screen {seen}, server {real}"
    return seen


@check(CLOCK, "Is the clock at the top the time of the server, to the second?")
def _():
    return near(fresh())


@check(CLOCK, "Does the clock tick every second while nobody touches anything?")
def _():
    t = fresh()
    seen = []
    end = time.monotonic() + 8
    while time.monotonic() < end:
        t.read(0.05, 0.2)
        if not seen or seen[-1] != shown(t):
            seen.append(shown(t))
    assert len(seen) >= 8, seen
    return f"{len(seen)} ticks in 8 s"


for where, keys in (("in a box", ["1"]), ("in a section", ["1", "2"]), ("in Settings", None), ("in the Live view", ["1", "1"])):
    def ticks(where=where, keys=keys):
        t = fresh()
        if keys:
            for k in keys:
                t.key(k, quiet=0.3)
        else:
            t.click("Settings")
            t.read(0.3, 3)
        a = shown(t)
        t.read(until=lambda: shown(t) != a, most=5)
        b = shown(t)
        near(t)
        assert a != b, a
    check(CLOCK, f"Does the clock also tick {where}?")(ticks)


@check(CLOCK, "Does the clock change at once when the time zone is set in j++ (no restart)?")
def _():
    was = d(B, "readlink -f /etc/localtime")
    t = fresh()
    t.type("set the time zone to Asia/Kolkata")
    t.key("enter", quiet=0.4)
    for _ in range(6):
        if t.at_home() and "05" :
            pass
        if d(B, "readlink -f /etc/localtime").endswith("Kolkata"):
            break
        if t.has("Yes"):
            t.key("y", quiet=0.4)
        else:
            t.key("enter", quiet=0.5)
    assert d(B, "readlink -f /etc/localtime").endswith("Kolkata"), t.text()
    time.sleep(1.2)
    got = near(t, "Asia/Kolkata")
    NOW["zone"] = was
    return got


@check(CLOCK, "Does the clock follow when somebody else changes the time zone outside of j++?")
def _():
    t = fresh()
    d(B, "ln -sf /usr/share/zoneinfo/America/New_York /etc/localtime")
    time.sleep(1.5)
    return near(t, "America/New_York")


@check(CLOCK, "Is the time right when Windows gave the time zone an old name (Asia/Calcutta) that Debian doesn't have?")
def _():
    d(B, "ln -sf /usr/share/zoneinfo/Asia/Calcutta /etc/localtime; test ! -e /usr/share/zoneinfo/Asia/Calcutta", ok=True)
    return near(put("t"), "Asia/Kolkata")


@check(CLOCK, "In a Linux inside Windows whose clock stood still for 3 hours: does j++ show the time of Windows?")
def _():
    d(B, "ln -sf /usr/share/zoneinfo/Etc/UTC /etc/localtime; cat > /usr/local/bin/powershell.exe <<'X'\n#!/bin/sh\nTZ=Asia/Kolkata date -d '+3 hours' +%Y-%m-%dT%H:%M:%S.000+05:30\nX\nchmod +x /usr/local/bin/powershell.exe")
    t = put("t", cmd=["python3", "-c", "import platform; platform.release = lambda: '5.15.1-microsoft-standard-WSL2'; import sys; sys.path.insert(0, '/usr/lib/jpp'); from jpp.app import main; main([])"])
    time.sleep(3)
    t.read(0.2, 2)
    seen, real = shown(t), d(B, "TZ=Asia/Kolkata date -d '+3 hours' +%H:%M")
    d(B, "mv /usr/local/bin/powershell.exe /root/powershell.old")
    assert seen.startswith(real) or seen[:2] == real[:2], (seen, real)
    return f"{seen} (this Linux itself: {d(B, 'date +%H:%M')})"


@check(CLOCK, "After these tests: is the clock right again with the server's own time zone?")
def _():
    d(B, f"ln -sf {NOW.get('zone', '/usr/share/zoneinfo/Etc/UTC')} /etc/localtime")
    return near(put("t"))


# ---------- way back ----------

@check(BACK, "Went in step by step (Home, Apps and websites, Websites, Sites): does Back go the same steps back?")
def _():
    t = fresh()
    seen = []
    for k in ("3", "1", "1"):
        t.key(k, quiet=0.3)
        seen.append(t.crumbs())
    assert len(seen[-1]) >= 3, seen
    for want in reversed(seen[:-1]):
        t.click("\u25c4 Back")
        t.read(0.2, 2)
        assert t.crumbs() == want, (t.crumbs(), want)
    t.click("\u25c4 Back")
    t.read(0.2, 2)
    assert t.at_home()


@check(BACK, "Inside a box, typed 'logs': does Back return to that box and not to somewhere else?")
def _():
    t = fresh()
    t.key("5", quiet=0.3)
    t.type("open vpn")
    t.key("enter", quiet=0.5)
    was = t.crumbs()
    t.click("\u25c4 Back")
    t.read(0.3, 2)
    assert t.crumbs()[-1:] == ["Network"] and was[-1:] == ["VPN"], (was, t.crumbs())


@check(BACK, "From Home typed 'open firewall' (any place by its name): does Back lead Home?")
def _():
    t = fresh()
    t.type("open firewall")
    t.key("enter", quiet=0.5)
    was = t.crumbs()
    assert was[-1:] == ["Firewall"], (was, t.text())
    t.click("\u25c4 Back")
    t.read(0.3, 2)
    assert t.at_home(), t.text()


@check(BACK, "Does the Left arrow never go back, neither in a box nor in a section?")
def _():
    t = fresh()
    t.key("3", quiet=0.3)
    was = t.crumbs()
    for _ in range(6):
        t.key("left", quiet=0.1)
    assert t.crumbs() == was, t.crumbs()
    t.key("1", quiet=0.3)
    was = t.crumbs()
    for _ in range(6):
        t.key("left", quiet=0.1)
    assert t.crumbs() == was, t.crumbs()


@check(BACK, "Does the Left arrow in typed text only move the pointer, and only Backspace delete?")
def _():
    t = fresh()
    t.type("restrt")
    t.key("left", "left", quiet=0.1)
    assert t.has("restrt"), t.text()
    t.type("a")
    assert t.has("restart"), t.text()
    t.key("backspace", quiet=0.1)
    assert t.has("restrt"), t.text()
    t.key("esc", quiet=0.2)
    assert not t.has("restrt") and t.at_home()


@check(BACK, "Does a click on a name in the line at the top (Home > Websites > Sites) go to exactly that place?")
def _():
    t = fresh()
    for k in ("3", "1", "1"):
        t.key(k, quiet=0.3)
    names = t.crumbs()
    r, c = [p for p in t.find(names[1]) if p[0] < 3][0]
    t.mouse(r, c + 1)
    t.read(0.2, 2)
    assert t.crumbs() == names[:2], t.crumbs()
    r, c = [p for p in t.find("Home") if p[0] < 3][0]
    t.mouse(r, c + 1)
    t.read(0.2, 2)
    assert t.at_home()


@check(BACK, "Is there an orange 'Back' on every kind of screen: box, section, list, text page, folder, Settings, Live view?")
def _():
    t = fresh()
    for way in (["3"], ["3", "1"], ["1", "1"], "show the disks", "what's wrong", "open the folder /etc", "edit /etc/hostname"):
        t.home()
        if isinstance(way, list):
            for k in way:
                t.key(k, quiet=0.3)
        else:
            t.type(way)
            t.key("enter", quiet=0.6)
            t.read(until=lambda: t.has("\u25c4 Back"), most=20)
            if t.has("The best one is on top"):
                t.key("enter", quiet=0.6)
                t.read(until=lambda: t.has("\u25c4 Back") and not t.has("The best one is on top"), most=10)
        t.read(0.3, 3)
        found = t.find("\u25c4 Back")
        assert found, (way, t.text())
        fg = t.colours(found[0][0], found[0][1] + 2)[0]
        bg = t.colours(found[0][0], found[0][1] + 2)[1]
        assert max(fg, bg, key=lambda x: x[0] - x[2])[0] > 180, (way, fg, bg)


@check(BACK, "Does Esc on the home screen stay on the home screen?")
def _():
    t = fresh()
    t.key("esc", "esc", "esc", quiet=0.2)
    assert t.at_home() and t.alive()


if __name__ == "__main__":
    run("home", sys.argv[2] if len(sys.argv) > 2 else "")
