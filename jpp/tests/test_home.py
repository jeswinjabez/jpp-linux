"""The home screen: live numbers in dots, everything inside its box, several servers, and what works from everywhere."""
import os
import re
import subprocess
import shutil
import tempfile
import time
import unittest
from unittest import mock

from test_mouse import app, code, find
from jpp import browser, containers, dots, homeboxes, lookup, match, menus, pulse, spec, system, theme
from jpp.steps import ACTIONS

SIZES = ((20, 60), (24, 80), (30, 100), (24, 124), (42, 124), (50, 160), (60, 220))
QUICK = "cpu  100 0 50 800 50 0 0 0\nMemTotal: 1000 kB\nMemAvailable: 600 kB\nup 90000\ntalks 12\nnet 1000 500"


def lively(a, cpu=37, mem=41, disk=71, names=("web1", "a-server-with-a-long-name"), **facts):
    """A home screen that knows something."""
    p = a.live.pulse
    for name in names:
        m = pulse.Machine({"name": name, "host": "10.0.0.9", "user": "x", "port": 22, "groups": []})
        m.state, m.cpu, m.mem = "on", cpu, mem
        p.others.append(m)
    for m in p.all:
        m.name = "a-very-long-host-name-for-one-server" if m.here else m.name
        m.cpu, m.mem, m.up, m.talks = cpu, mem, 90000000, 12345
        m.disks = [("/", disk, 10 ** 13), ("/srv/a/very/long/way/to/a/disk", 100, 5 * 10 ** 9), ("/boot", 3, 10 ** 8)]
        m.apps, m.boxes = {"nginx": True, "mariadb": False}, {"running": 12, "exited": 3}
        m.facts = {"firewall": "on", "ssh": "on", "tries": "123456", "updates": "1234", "ports": "123", "vpn": "on", "ping": "1234.5", "shares": "12", "sites": "123", "people": "1234", "online": "12", **facts}
        m.certs = [3]
        for i in range(400):
            for q, v in ((m.cpus, i % 100), (m.downs, i * 10 ** 7), (m.ups, i * 10 ** 5), (m.moved, (i / 2, 10 ** 6 * (i % 40)))):
                q.append(v)
        m.down_now, m.up_now = 123456789012, 98765432
    return p


def find_all(a, text):
    return [(y, m.start()) for y, ln in enumerate(a.scr.lines()) if y > 4 for m in re.finditer(re.escape(text), ln)]


def inside(a, name):
    """The text in the box with this name."""
    a.draw()
    i = next(i for i, it in enumerate(a.stack[-1].items) if it.title == name)
    r0, r1, x0, x1 = a.regions[i]
    return [ln.ljust(300)[a.left + x0:a.left + x1] for ln in a.scr.lines()[r0:r1 + 1]]


class AnotherServer(unittest.TestCase):
    """The numbers of another server come from one shell there. With admin rights, when this login has them without a password."""

    def start(self, **env):
        import subprocess
        script = 'echo "own=$1 as $(id -u)"\nexit\n'
        return subprocess.run(["sh", "-c", pulse.START], input=script, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "XDG_SESSION_ID": "7", **env}).stdout.strip()

    def test_it_knows_its_own_login(self):
        self.assertIn("own=7", self.start())
        self.assertIn("own=$1", pulse.LOOP)

    def test_processor_is_there_with_the_others(self):
        """The use of the processor needs two looks. On another server both come before the slow part, not seconds after it."""
        m = pulse.Machine({"name": "x", "host": "10.0.0.9", "user": "x", "port": 22, "groups": []})
        p = subprocess.Popen(["sh", "-s", "1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
        try:
            p.stdin.write(pulse.LOOP)
            p.stdin.close()
            block = []
            for ln in p.stdout:
                if ln == "@slow\n":
                    break
                if ln == "@quick\n":
                    block = []
                elif ln == "@end\n":
                    m.quick(block)
                else:
                    block.append(ln.rstrip())
        finally:
            pulse.Pulse._end(p)
            p.stdout.close()
            p.wait()
        self.assertIsNotNone(m.cpu)
        self.assertIsNotNone(m.down_now)

    def test_it_takes_the_rights_this_login_has_and_asks_for_nothing(self):
        self.assertIn("sudo -n", pulse.START)
        self.assertNotIn("sudo sh", pulse.START)

    def test_a_dead_connection_is_noticed_soon(self):
        every, times = (int(o.split("=")[1]) for o in pulse.NOTICE if "=" in o)
        self.assertLessEqual(every * times, 20)


class ThisServer(unittest.TestCase):
    """LOCKED and CERTS are only for admins. Where sudo never asks for a password, the boxes show them too."""

    def pulse(self, sudo, admins=("anita",), **more):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        with open(d + "/sudo", "w") as f:
            f.write(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {d}/log\n{sudo}\n")
        os.chmod(d + "/sudo", 0o755)
        for m in (mock.patch.dict(os.environ, {"PATH": d + ":" + os.environ["PATH"]}), mock.patch("os.geteuid", return_value=1000), mock.patch.object(system, "me", return_value="anita"),
                  mock.patch.object(system, "admins", return_value=set(admins))):
            m.start()
            self.addCleanup(m.stop)
        p = pulse.Pulse()
        self.addCleanup(p._close)
        return p, lambda: open(d + "/log").read().splitlines() if os.path.exists(d + "/log") else []

    def test_with_the_rights_of_an_admin_and_one_line_in_the_log(self):
        p, log = self.pulse("shift 2; WHO=root exec \"$@\"")
        for n in (1, 2, 3):
            self.assertEqual(p._ask(f"echo {n} $WHO; cat; echo @end"), f"{n} root\n@end\n")
        self.assertEqual(log(), ["-n -k sh -c :", "-n -k sh -s"])

    def test_without_them_as_before(self):
        p, log = self.pulse("exit 1")
        for _ in range(3):
            self.assertEqual(p._ask("echo ${WHO:-me}; echo @end"), "me\n@end\n")
        self.assertEqual(log(), ["-n -k sh -c :"])

    def test_nobody_else_is_written_down_as_refused(self):
        p, log = self.pulse("exit 1", admins=("ben",))
        self.assertEqual(p._ask("echo me; echo @end"), "me\n@end\n")
        self.assertEqual(log(), [])

    def test_when_that_shell_ends_or_hangs(self):
        p, _ = self.pulse("shift 2; [ \"$2\" = -s ] && exit; exec \"$@\"")
        self.assertEqual(p._ask("echo fine; echo @end"), "fine\n@end\n")
        p, _ = self.pulse("shift 2; exec \"$@\"")
        self.assertIsNone(p._ask_admin("sleep 5; echo @end", patience=0.2))
        self.assertIsNone(p._shell)


class Home(unittest.TestCase):
    def setUp(self):
        self.addCleanup(theme.characters, "square")

    def test_everything_stays_inside_its_box(self):
        for size in SIZES:
            for much in (0, 71, 100):
                with self.subTest(size=size, much=much):
                    a = app(*size)
                    lively(a, much, much, much)
                    for it in a.stack[-1].items[1:]:
                        if a.stack[-1].items.index(it) not in a.regions:
                            continue                        # a small window scrolls
                        box = inside(a, it.title)
                        self.assertTrue(box[0][0] in "\u250c\u256d" and box[0][-1] in "\u2510\u256e" and ("FILES" in box[1] or it.title != "Files and storage"), box)
                        self.assertTrue(box[-1][0] in "\u2514\u2570" and box[-1][-1] in "\u2518\u256f", box)
                        for ln in box[1:-1]:
                            self.assertTrue(ln[0] == ln[-1] == "\u2502" and (size == (24, 80) or ln[1] == ln[-2] == " "), box)

    def test_the_bars_are_as_long_as_the_number(self):
        for wide in (10, 23, 40):
            for fine in (False, True):
                with mock.patch.object(theme, "fine_dots", return_value=fine):
                    lengths = []
                    for value in range(0, 101, 5):
                        d = dots.Dots(wide, 1)
                        lit = set()
                        d.set = lambda x, y, tone: lit.add(x) if tone == "orange" else None
                        dots.bar(d, 0, 0, d.w, value, "orange")
                        lengths.append(len(lit) / d.w * 100)
                    self.assertEqual(lengths, sorted(lengths))
                    self.assertTrue(all(abs(n - v) <= 100 / d.w + 1 for n, v in zip(lengths, range(0, 101, 5))), lengths)

    def test_over_80_percent_is_red_and_stopped_apps_are_orange(self):
        self.assertEqual([homeboxes.hot(n) for n in (None, 0, 80, 81, 100)], [False, False, False, True, True])

        def drawn(picture, **more):
            a = app(42, 124)
            lively(a, **more)
            box = homeboxes.Box(a, homeboxes.WIDE, homeboxes.HIGH)
            return box, picture
        for cpu, tone in ((82, "red"), (46, "white")):
            box, _ = drawn(None, cpu=cpu)
            homeboxes.running(box)
            self.assertEqual([box.cells[4, c][1] for c in range(4, 12) if box.cells.get((4, c), " ")[0] in "0123456789"], [tone] * 2)
        for apps, tone in (({"nginx": True, "redis": False}, "orange"), ({"nginx": True}, "white")):
            box, _ = drawn(None)
            box.m.apps, box.m.boxes = apps, {}
            homeboxes.apps(box)
            self.assertEqual(box.cells[homeboxes.HIGH - 2, 12][1], tone)

    def test_the_home_screen_is_the_picture(self):
        """The places of the boxes and the words of docs/home-dot.png, in a window of 124 x 42."""
        a = app(42, 124)
        theme.characters("round", True)
        p = lively(a, names=("db-01", "app-02", "cache-01", "k8s-03"), locked="1")
        p.here.name = "web-01"
        a.draw()
        lines = a.scr.lines()
        self.assertTrue(lines[0].startswith(" Home > web-01"), lines[0])
        self.assertTrue(lines[2].startswith(" J++  SERVER OVERVIEW"))
        for y in (4, 20):
            self.assertEqual([x for x, ch in enumerate(lines[y]) if ch == "\u256d"], [1, 32, 63, 94])
        self.assertEqual([ln.index(n) for ln, n in ((lines[5], "01 KEEP"), (lines[5], "02 PEOPLE"), (lines[21], "05 NETWORK"), (lines[21], "07 MACHINES"))], [4, 35, 4, 66])
        for y, words in ((16, "DISK UP LOGS USERS GROUPS LOCKED RUNNING STOPPED SITES FREE BACKUP SHARES"), (32, "PORTS VPN PING UPDATES CERTS SSH ONLINE VMS PODS")):
            self.assertEqual([n for n in words.split() if n not in lines[y]], [])
        self.assertEqual([lines[23 + 2 * n][68:76].strip() for n in range(4)], ["db-01", "app-02", "cache-01", "k8s-03"])     # not the one that is open
        self.assertIn("5/5", lines[33])
        self.assertTrue(lines[38].startswith(" \u2502 >"))
        self.assertEqual(lines[41].split(), "A actions L linux / search 1-8 open box F favorites ? help Q quit".split())

    def test_the_shield_shows_nothing_that_is_not_known(self):
        drawn = []
        for wall in ("on", "off", None):
            a = app(30, 100)
            lively(a, firewall=wall)
            if wall is None:
                a.live.pulse.here.facts.pop("firewall")
            with mock.patch.object(homeboxes, "shield", side_effect=lambda b, row, col, high, tone: drawn.append(tone)):
                a.draw()
        self.assertEqual(drawn, ["orange", "red", None])

    def test_five_people_orange_is_here_white_exists_grey_is_free(self):
        for users, here, root, want in ((3, 1, 0, "grey grey white white orange"), (4, 1, 0, "grey white white white orange"), (0, 0, 0, "grey grey grey grey grey"), (2, 0, 1, "grey grey white white orange"),
                                        (24, 1, 0, "white white white white orange"), (24, 7, 0, "white orange orange orange orange"), (5, 5, 0, "orange orange orange orange orange"), (1, 0, 0, "grey grey grey grey white")):
            tones = []
            a = app(42, 124)
            lively(a, users=str(users), here=str(here), rooted=str(root))
            with mock.patch.object(homeboxes.Sketch, "dot", autospec=True, side_effect=lambda s, x, y, tone: tones.append((x, tone))):
                homeboxes.people(homeboxes.Box(a, 38, 10))
            seen = [next(t for x, t in tones[n * 28:]) for n in range(5)]
            self.assertEqual(" ".join("grey" if t == "track" else t for t in seen), want, (users, here, root))

    def test_who_counts_as_here(self):
        part = "ids=$(" + pulse.SLOW.split("ids=$(", 1)[1].split("\nunits=", 1)[0]
        with tempfile.TemporaryDirectory() as d:
            rows = {"1": ("anita", "user", "active"), "2": ("anita", "user", "online"), "3": ("ben", "manager", "active"), "4": ("carl", "background", "active"), "5": ("dora", "user", "closing"), "6": ("root", "user", "active"),
                    "7": ("lightdm", "greeter", "active"), "8": ("emil", "user", "active")}
            blocks = "\n\n".join(f"Id={i}\nName={n}\nClass={c}\nState={s}" for i, (n, c, s) in rows.items())
            with open(f"{d}/loginctl", "w") as f:
                f.write(f"#!/bin/sh\nif [ $1 = list-sessions ]; then echo '      1 1000 anita - 5 user pts/0 no -'; else cat <<'E'\n{blocks}\nE\nfi\n")
            with open(f"{d}/id", "w") as f:
                f.write("#!/bin/sh\necho frida\n")
            for f in ("loginctl", "id"):
                os.chmod(f"{d}/{f}", 0o755)
            for start, want in (("", "here 2\nrooted 1\n"), ("own=8; ", "here 1\nrooted 1\n"), ("me=yes; unset SUDO_USER; ", "here 3\nrooted 1\n"), ("me=yes; SUDO_USER=anita; ", "here 2\nrooted 1\n")):
                self.assertEqual(system.run(["sh", "-c", f"PATH={d}:$PATH; {start}{part}"])[1], want, start)

    def test_a_disk_has_no_file_as_its_name(self):
        code_, out = system.run(["sh", "-c", pulse.SLOW], timeout=60)
        names = [ln.split(" ", 3)[3] for ln in out.splitlines() if ln.startswith("disk ")]
        self.assertTrue(all(os.path.isdir(n) for n in names), names)

    def test_a_click_on_a_server_switches_and_only_its_own_row_does(self):
        a = app(30, 100)
        p = lively(a)
        a.draw()
        y, x = find(a, "web1")
        right = a.scr.lines()[y].rindex("\u2502")
        for row, name in ((y, "web1"), (y - 1, p.here.name)):      # this server stands first
            keys = code("left", row, x)
            a.scr.keys, a.scr.ends = list(keys), True
            with self.assertRaises(SystemExit):
                a.loop()
            self.assertEqual(p.viewed.name, name)
            self.assertEqual(len(a.stack), 1)
        self.assertLess(x, right)
        p.view = "web1"
        a.go_back()
        self.assertTrue(p.viewed.here)

    def test_the_line_with_more_servers_has_its_own_row(self):
        """Nothing in the box lies on top of something else, however many servers there are."""
        for rows, cols in ((42, 124), (30, 100), (24, 80)):
            for many in range(1, 17):
                a = app(rows, cols)
                p = lively(a, names=[f"web-{n:02}-with-a-long-name" for n in range(many)])
                a.draw()
                spots = [(row, x0, x1) for row, x0, x1, does in a.hot if does[0] == "server"]
                self.assertEqual(len({row for row, _, _ in spots}), len(spots), (rows, cols, many))
                more = [at for at in find_all(a, "more >") if at[0] >= min(row for row, _, _ in spots)]
                self.assertEqual([row for row, x in more if row in {r for r, _, _ in spots}], [], (rows, cols, many))
                if more:
                    self.assertEqual((len(self.clicked(a, more[0])[0]), p.viewed.here), (1, True))
                    a.last_click = 0, 0, 0
                    self.assertEqual((self.clicked(a, *more[:1] * 2)[0][-1], p.viewed.here), ("Many servers", True), (rows, cols, many))

    # ---------- a click on a number or a picture goes to its own place ----------
    GOES = {"DISK": "Disks and swap", "LOGS": "Logs", "USERS": "People", "GROUPS": "Groups", "LOCKED": "People", "SITES": "Sites", "FREE": "Disks and swap", "BACKUP": "Backups and snapshots",
            "SHARES": "Network shares", "PORTS": "Ports", "VPN": "VPN", "PING": "Test a connection", "UPDATES": "Updates and sources", "CERTS": "HTTPS certificates",
            "SSH": "Remote login", "FIREWALL": "Firewall", "FAILED LOGINS": "Who logged in", "ONLINE": "Many servers", "VMS": "Virtual machines", "PODS": "Kubernetes"}
    STARTS = {"UP": ("proc.top", "cpu"), "RUNNING": ("apps.state", "running"), "STOPPED": ("apps.state", "stopped")}

    def test_a_picture_opens_its_box_with_a_double_click(self):
        """One click on the dots chooses the box, and two open the box itself, never a place inside it."""
        def boxes(a):
            return [(y, x) for y, ln in enumerate(a.scr.lines()) for x, ch in enumerate(ln) if y > 4 and "\u2800" < ch < "\u2900"]
        for fine in (True, False):
            a = app(42, 124)
            theme.characters("round", fine)
            lively(a, firewall="on", fails="3")
            a.draw()
            dots_ = boxes(a) if fine else []
            dots_ += [p for w in ("CPU", "MEM") for p in find_all(a, w)]
            self.assertTrue(len(dots_) > 100 or not fine)
            for button in ("left", "double"):
                for y, x in dots_[::17]:
                    with self.subTest(fine=fine, place=(y, x), button=button):
                        if any(row == y and x0 <= x < x1 and does[0] == "server" for row, x0, x1, does in a.hot):
                            continue                        # the small bar next to a server belongs to its line
                        at = self.box_at(a, y, x)
                        crumbs, started = self.clicked(a, *[(y, x)] * (2 if button == "double" else 1))
                        if button == "double" and at is not None:
                            it = a.stack[0].items[at]
                            self.assertEqual((crumbs[1:], started), ([it.title] if it.title != "Favorites" else crumbs[1:2], []))
                            a.stack, a.opened_at = a.stack[:1], (0, 0)
                            a.draw()
                            continue
                        self.assertEqual((len(crumbs), started), (1, []))
                        if at is not None:
                            self.assertEqual((a.stack[0].sel, a.stack[0].marked), (at, True))

    def box_at(self, a, y, x):
        """The number of the box whose picture is there."""
        from jpp import homeboxes
        return next((a.click(row, col) for row, x0, x1, does in a.hot if does == homeboxes.PICTURE and row == y and x0 <= x < x1 for col in [x]), None)

    def clicked(self, a, *presses):
        """What a click there does: the place where j++ is then, and the job that it started."""
        started, before = [], a.run_action

        def run(name, target=None, said=None):
            if name.startswith("go:"):
                before(name, target, said)
            else:
                started.append((name, target))
        with mock.patch.object(a, "run_action", side_effect=run):
            a.scr.keys, a.scr.ends = [k for y, x in presses for k in code("left", y, x)], True
            with self.assertRaises(SystemExit):
                a.loop()
        return a.stack[-1].crumbs, started

    def test_every_number_goes_to_its_own_place(self):
        for word in [*self.GOES, *self.STARTS]:
            for below in (0, 1):
                for twice in (1, 2):
                    with self.subTest(word=word, below=below, twice=twice):
                        a = app(42, 124)
                        lively(a)
                        a.draw()
                        y, x = next((y, m.start()) for y, ln in enumerate(a.scr.lines()) if y > 5 for m in re.finditer(rf"\b{word}", ln))
                        crumbs, started = self.clicked(a, *[(y + below, x)] * twice)
                        if twice == 1:                      # one click only chooses the box
                            self.assertEqual((len(crumbs), started, a.stack[0].marked), (1, [], True))
                            self.assertIn(a.click(y, x), (a.stack[0].sel,))
                        elif word in self.STARTS:
                            self.assertEqual(started, [self.STARTS[word]])
                        else:
                            self.assertEqual((crumbs[-1], started), (self.GOES[word], []))
                            self.assertFalse(a.stack[-1].scroll)

    def test_the_visits_stand_in_the_picture(self):
        a = app(42, 124)
        lively(a)
        with mock.patch.object(pulse.Machine, "requests", return_value=([1, 5, 9] * 8, 5, 1200000)):
            a.draw()
            self.assertIn("REQUESTS / MIN 9", inside(a, "Apps and websites")[9])
            self.assertIn("AVG 5.0  VOLUME 1.2 MB", inside(a, "Apps and websites")[10])
            for word in ("REQUESTS / MIN", "VOLUME", "AVG"):        # they belong to the picture
                self.assertEqual(len(self.clicked(a, find(a, word))[0]), 1)
                self.assertEqual(self.clicked(a, *[find(a, word)] * 2)[0][1:], ["Apps and websites"])
                a.stack, a.spent, a.last_click, a.opened_at = a.stack[:1], None, (0, 0, 0), (0, 0)
                a.draw()

    def test_the_bars_are_measured_against_the_average(self):
        a = app(42, 124)
        lively(a)
        numbers = [0, 10, 20, 40, 80, 400] + [20] * 18
        for found in ("requests", "traffic"):
            with mock.patch.object(pulse.Machine, "requests", return_value=None), mock.patch.object(pulse.Machine, found, return_value=(numbers, 20, 5)):
                box = homeboxes.Box(a, homeboxes.WIDE, homeboxes.HIGH)
                dots_ = {}
                with mock.patch.object(homeboxes.Sketch, "dot", lambda s, x, y, tone="white": dots_.setdefault(x // 2, []).append(tone)):
                    homeboxes.apps(box)
                high = [len(dots_[i]) for i in range(24)]
                self.assertEqual((high[0], dots_[0]), (1, ["track"]))
                self.assertTrue(high[1] < high[2] < high[3] == high[4] == high[5] == 10 and high[2] == 5 and set(high[6:]) == {5}, high)
                self.assertEqual([dots_[i][0] for i in (20, 21, 23)], ["white", "orange", "orange"])

    def test_visits_and_volume_come_from_the_logs_of_all_sites(self):
        m = pulse.Machine({"name": "x", "host": "", "user": "", "port": 22, "groups": []})
        self.assertIsNone(m.requests(4))
        m.slow(["clock 01/Jan/2027:00:02:30", "visits 31/Dec/2026:23:58 6 600", "visits 01/Jan/2027:00:01 3 30", "visits 31/Dec/2026:20:00 9 9", "lately 2 50"])
        self.assertEqual(m.requests(5), ([6, 0, 0, 3, 2], 9 / 4, 50))
        m.slow(["clock 01/Jan/2027:00:03:30", "visits 01/Jan/2027:00:01 1 10", "visits 01/Jan/2027:00:02 4 40", "lately 0 0"])      # the end of the log knows less about 00:01
        self.assertEqual(m.requests(3), ([3, 4, 0], 13 / 5, 0))
        with tempfile.TemporaryDirectory() as d:
            for web, lines in (("nginx", {"access.log": 1, "shop.access.log": 3, "shop.error.log": 9}), ("apache2", {"other_vhosts_access.log": 2})):
                os.mkdir(f"{d}/{web}")
                for name, n in lines.items():
                    with open(f"{d}/{web}/{name}", "w") as f:
                        now = time.strftime("%d/%b/%Y:%H:%M:%S +0000")
                        f.write((("shop.test:80 " if "vhosts" in name else "") + f'10.0.0.7 - - [{now}] "GET /a?b=[1] HTTP/1.1" 200 1000 "-" "curl"\n') * n)
            out = system.run(["sh", "-c", "export LC_ALL=C; turn=0\n" + pulse.SLOW.replace("/var/log/", d + "/")], timeout=60)[1]
        self.assertRegex(out, r"(?m)^lately 6 6000$")
        self.assertEqual(sum(int(ln.split()[2]) for ln in out.splitlines() if ln.startswith("visits ")), 6)

    def test_the_volume_without_visits(self):
        m = pulse.Machine({"name": "x", "host": "", "user": "", "port": 22, "groups": []})
        self.assertIsNone(m.traffic(4))
        for at in range(100, 140):
            m.moved.append((at, 1000 if at < 130 else 4000))
        numbers, usual, lately = m.traffic(5)
        self.assertEqual((numbers, usual, lately), ([0, 60000, 60000, 60000, 240000], 105000, 105000))

    # ---------- the name of the server ----------
    def test_a_click_on_the_name_of_the_server_shows_the_others(self):
        for size in ((24, 80), (42, 124)):
            a = app(*size)
            p = lively(a, names=("db-01", "app-02"))
            p.here.name, p.others[1].state = "web-01", "away"
            a.draw()
            y, x = find(a, "web-01")
            self.assertEqual(y, 0)
            seen, wants = [], [1, 0, None, 3]
            jobs = []
            with mock.patch.object(a, "popup", side_effect=lambda y, x, title, rows: seen.append(rows) or wants[len(seen) - 1]), mock.patch.object(a, "run_action", side_effect=lambda *r: jobs.append(r)):
                for shown in ("db-01", "web-01", "web-01", "web-01"):
                    a.spent, a.last_click, a.scr.keys, a.scr.ends = None, (0, 0, 0), code("left", y, x), True
                    with self.assertRaises(SystemExit):
                        a.loop()
                    self.assertEqual(p.viewed.name, shown)
                    self.assertTrue(a.scr.lines()[0].startswith(f" Home > {shown}"))
            self.assertEqual([r[0].split()[0] for r in seen[0]], ["web-01", "db-01", "app-02", "Add"])
            self.assertEqual([bool(r[1]) for r in seen[1]], [False, True, False, False])
            self.assertIn("doesn't answer", seen[0][2][0])
            self.assertEqual(jobs, [("servers.add",)])

    def test_the_name_and_what_is_empty_belong_to_the_box(self):
        a = app(42, 124)
        lively(a)
        a.draw()
        y, x = find(a, "NETWORK")
        self.assertEqual(self.clicked(a, (y, x)), (["j++"], []))
        self.assertEqual(a.stack[-1].items[a.stack[-1].sel].title, "Network")
        a.last_click = (0, 0, 0)
        self.assertEqual(self.clicked(a, (y, x), (y, x)), (["j++", "Network"], []))

    def test_every_target_is_there_and_stays_in_its_box(self):
        seen = set()
        for size in SIZES:
            a = app(*size)
            lively(a, updates="5")
            _, regions, spots = homeboxes.screen(a, a.stack[-1], min(size[1] - 2, 4 * homeboxes.WIDE + 3), size[0] - 6)
            for row, left, right, does in spots:
                self.assertTrue(any(r0 < row < r1 and x0 < left < right <= x1 - 1 for r0, r1, x0, x1 in regions.values()), (size, row, left, right, does))
                if does[0] == "open" and does[1] != "favorites":
                    seen.add(does)
                    self.assertTrue(all(n in match.SCREENS if n.startswith("go:") else n in ACTIONS for n in does[1:3 if len(does) == 4 else 2]), does)
        self.assertGreater(len(seen), 20)

    def test_the_numbers_of_another_server_are_about_that_one(self):
        for word, there in (("PORTS", True), ("VMS", True), ("ONLINE", False)):
            a = app(42, 124)
            lively(a).view = "web1"
            a.draw()
            with mock.patch("jpp.app.servers.work_there") as asks:
                self.assertEqual((len(self.clicked(a, find(a, word))[0]), asks.called), (1, False), word)
                a.last_click = 0, 0, 0
                crumbs, started = self.clicked(a, *[find(a, word)] * 2)
            self.assertEqual((asks.called, len(crumbs) == 1, started), (there, there, []), word)

    def test_more_clicks_after_a_double_click_dont_count(self):
        """Four quick clicks on a number open its place, and nothing that is under the pointer by then."""
        a = app(42, 124)
        lively(a)
        a.draw()
        crumbs, started = self.clicked(a, *[find(a, "UPDATES")] * 4)
        self.assertEqual((crumbs[-1], started), ("Updates and sources", []))

    def test_one_click_is_enough_in_the_line_at_the_top(self):
        a = app(42, 124)
        lively(a)
        a.draw()
        top = {does[1]: (row, x0) for row, x0, x1, does in a.hot if does[0] == "open" and does[1] in ("alerts", "servers")}
        with mock.patch.object(a, "switch_server") as asks, mock.patch.object(a, "show_health") as shows:
            for name, at in top.items():
                self.clicked(a, at)
                self.assertTrue((asks if name == "servers" else shows).called, name)

    def test_the_lists_of_what_runs_and_what_is_stopped(self):
        a = app(42, 124)
        here = a.live.pulse.here
        here.apps, here.boxes = {"nginx": True, "mariadb": False}, {"running": 1, "exited": 1, "created": 1}
        ps = [("shop", "img", "running", "Up 3 days", ""), ("old", "img", "exited", "Exited (1) 2 days ago", ""), ("new", "img", "created", "Created", "")]
        seen = []
        with mock.patch.object(containers, "apps", return_value=ps), mock.patch.object(system, "is_active", side_effect=lambda n: "active" if n == "nginx" else "failed"), \
                mock.patch.object(system, "list_services", return_value=[("nginx", "running", "A web server")]), \
                mock.patch.object(a, "choose", side_effect=lambda title, rows, *r, things=None, **k: seen.append((title, [t.name for t in things], [t.kind for t in things]))):
            for which in ("running", "stopped", None):
                a.run_action("apps.state", which)
            here.apps, here.boxes = {"nginx": True}, {}
            with mock.patch.object(a, "page") as page:              # a page with Back, and not only a line above
                a.run_action("apps.state", "stopped")
        page.assert_called_once_with("Stopped", "No app is stopped.")
        self.assertEqual(seen, [("Running", ["nginx", "shop"], ["service", "app"]), ("Stopped", ["mariadb", "old"], ["service", "app"]),
                                ("Running and stopped", ["mariadb", "old", "nginx", "shop"], ["service", "app", "service", "app"])])

    def test_the_numbers_come_from_the_script(self):
        m = pulse.Machine({"name": "x", "host": "", "user": "", "port": 22, "groups": []})
        m.quick(["cpu  100 0 100 800 0 0 0 0"], now=1)
        m.quick(["cpu  150 0 150 900 0 0 0 0"], now=2)
        self.assertEqual(m.cpu, 50)
        m.slow(["disk 71% 1000 /", "app nginx on", "app redis off", "box exited 2", "firewall off", "cert 3"])
        self.assertEqual((m.disks, m.running()[:2], m.facts["firewall"]), ([("/", 71, 1024000)], (1, 3), "off"))


class LastBackup(unittest.TestCase):
    def test_the_time_stays_the_same(self):
        m = pulse.Machine({"name": "x", "host": "", "user": "", "port": 22, "groups": []})
        at = int(time.time()) // 60 * 60 - 3600 + 42                    # an hour ago, 42 seconds after the full minute
        for late in (0, 15, 19, 40):                                    # the answer is up to 20 seconds old when it is shown
            m.facts["backup"] = f"{at} {int(time.time()) - late}"
            self.assertEqual(m.saved_at(), time.strftime("%H:%M", time.localtime(at)))
        m.facts["backup"] = f"{at - 3 * 86400} {int(time.time())}"
        self.assertEqual(m.saved_at(), "3d")
        m.facts["backup"] = f" {int(time.time())}"
        self.assertIsNone(m.saved_at())


class Everywhere(unittest.TestCase):
    """What works on every screen."""

    def test_the_five_quick_jobs(self):
        for text, job in (("ip address", "net.ip"), ("my ip", "net.ip"), ("disk space", "disks.free"), ("free space", "disks.free"), ("who's logged in", "users.who"), ("who is online", "users.who"),
                          ("uptime", "sys.uptime"), ("how long is the server up", "sys.uptime"), ("open ports", "net.ports"), ("which ports are open", "net.ports")):
            self.assertEqual(match.quick(text), job, text)
        for text in ("change my ip address", "disk", "open", "close port 80", "log out", "ports", "delete logged in users"):
            self.assertIsNone(match.quick(text), text)
        self.assertLessEqual(set(match.QUICK), {o["action"] for _, _, o in spec.every()})

    def test_refresh_is_only_on_live_screens(self):
        def rows(job):
            a = app()
            a.running, seen = job, []
            a.popup = lambda y, x, name, rows: seen.append([r[0] for r in rows])
            a.context(None, "A title")
            return seen[0]
        for job in ("services.all", "logs.errors", "disks.free", "users.who"):
            self.assertEqual(rows(job)[0], "Refresh", job)
        for job in ("users.all", "sites.all", "ssh.settings"):
            self.assertNotIn("Refresh", rows(job), job)
        self.assertNotIn("sites.settings", menus.LIVE)

    def test_the_browser_knows_web_addresses(self):
        for text, url in (("debian.org", "https://debian.org"), ("http://a.b/c?d=e", "http://a.b/c?d=e"), ("localhost:8080", "http://localhost:8080"), ("192.168.1.4", "http://192.168.1.4"), ("8.8.8.8", "https://8.8.8.8")):
            self.assertEqual(browser.whole(text), url)
        for text in ("debian.org", "www.example.com", "https://example.com/a/b", "news.example.co.uk/x"):
            self.assertTrue(browser.is_address(text), text)
        for text in ("notes.txt", "nginx.service", "show my sites", "docker", "a.b", "10.0.0.9"):
            self.assertFalse(browser.is_address(text), text)

    def test_an_own_site_opens_its_menu_and_not_the_browser(self):
        a = app()
        with mock.patch.object(lookup, "things", return_value=([("blog", "Website", None)], True)):
            self.assertTrue(a.own_site("blog.example.com"))
        with mock.patch.object(lookup, "things", return_value=([("blog", "Website", None)], False)):
            self.assertFalse(a.own_site("example.com"))


if __name__ == "__main__":
    unittest.main()
