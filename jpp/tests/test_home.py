"""The home screen: live numbers in dots, everything inside its box, several servers, and what works from everywhere."""
import os
import shlex
import unittest
from unittest import mock

from test_mouse import app, code, find
from jpp import browser, dots, homeboxes, lookup, match, menus, pulse, spec, system, theme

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
            for q, v in ((m.cpus, i % 100), (m.downs, i * 10 ** 7), (m.ups, i * 10 ** 5), (m.talked, i % 40)):
                q.append(v)
        m.down_now, m.up_now = 123456789012, 98765432
    return p


def inside(a, name):
    """The text in the box with this name."""
    a.draw()
    i = next(i for i, it in enumerate(a.stack[-1].items) if it.title == name)
    r0, r1, x0, x1 = a.regions[i]
    return [ln.ljust(300)[a.left + x0:a.left + x1] for ln in a.scr.lines()[r0:r1 + 1]]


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
        self.assertIn("4/4", lines[33])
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
        for row, name in ((y, "web1"), (y - 2, "web1"), (y, p.here.name)):     # the one that is open isn't in the list, so then the own one is there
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

    def test_the_numbers_come_from_the_script(self):
        m = pulse.Machine({"name": "x", "host": "", "user": "", "port": 22, "groups": []})
        m.quick(["cpu  100 0 100 800 0 0 0 0"], now=1)
        m.quick(["cpu  150 0 150 900 0 0 0 0"], now=2)
        self.assertEqual(m.cpu, 50)
        m.slow(["disk 71% 1000 /", "app nginx on", "app redis off", "box exited 2", "firewall off", "cert 3"])
        self.assertEqual((m.disks, m.running()[:2], m.facts["firewall"]), ([("/", 71, 1024000)], (1, 3), "off"))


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
        self.assertIsNone(browser.wrong("debian.org"))
        self.assertTrue(browser.wrong("no address"))

    def test_the_browser_never_gives_the_shell_something_to_run(self):
        for typed in ("a.b/$(id)", "http://a.b/`id`&x=1|y"):
            a, ran = app(), []
            a.interactive = lambda cmd, **k: ran.append(shlex.split(cmd)) or 0
            with mock.patch.object(browser, "need", return_value=True), mock.patch("jpp.app.save_settings"), mock.patch.object(a, "fill_in", return_value=True):
                a.run_action("browser.open", typed)
            self.assertEqual([(c[0], c[-1]) for c in ran], [("w3m", browser.whole(typed))])
            self.assertNotIn("--", ran[0])                  # w3m doesn't know that one

    def test_an_own_site_opens_its_menu_and_not_the_browser(self):
        a = app()
        with mock.patch.object(lookup, "things", return_value=([("blog", "Website", None)], True)):
            self.assertTrue(a.own_site("blog.example.com"))
        with mock.patch.object(lookup, "things", return_value=([("blog", "Website", None)], False)):
            self.assertFalse(a.own_site("example.com"))


if __name__ == "__main__":
    unittest.main()
