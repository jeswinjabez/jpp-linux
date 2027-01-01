"""The mouse: one click chooses, a double click opens, the right button shows a menu of jobs."""
import curses
import itertools
import unittest
from unittest import mock

from helpers import QuietApp
from test_screens import SIZES, Paper, make
from jpp import liveview, menus, spec, system, theme, ui
from jpp.steps import ACTIONS
from jpp.things import Again, Text, Thing, about


def code(what, y, x):
    """What a terminal sends for a mouse button."""
    button = {"left": 0, "right": 2, "up": 64, "down": 65}[what]
    return list(f"\x1b[<{button};{x + 1};{y + 1}M") + ([] if what in ("up", "down") else list(f"\x1b[<{button};{x + 1};{y + 1}m"))


class Layers(Paper):
    """A popup is drawn over other text. That is only right for the popup."""

    def addstr(self, y, x, text, attr=0):
        for n, _ in enumerate(text):
            self.cells.pop((y, x + n), None)
        super().addstr(y, x, text, attr)

    escs, ends = 0, False

    def get_wch(self):
        """When the keys are used up, somebody presses Esc."""
        if not self.keys:
            if self.ends:
                raise SystemExit
            self.escs += 1
            if self.escs > 40:
                raise AssertionError("Esc doesn't close this:\n" + self.text())
            if self.escs % 2:
                return "\x1b"
        return super().get_wch()


def app(rows=24, cols=80, keys=()):
    a = make(rows, cols)
    a.scr = Layers(rows, cols, keys)
    a.stack = [a.home()]
    return a


def find(a, text):
    for y, ln in enumerate(a.scr.lines()):
        if text in ln:
            return y, ln.index(text)
    raise AssertionError(f"{text!r} isn't on the screen:\n{a.scr.text()}")


THINGS = {
    "registry": Thing("registry", "10.0.0.5:5000"), "stored": Thing("stored", "shop/web", image="10.0.0.5:5000/shop/web:1"), "shopapp": Thing("shopapp", "jellyfin", here="films"), "netextra": Thing("netextra", "vlan30"),
    "wifi": Thing("wifi", "Home", on=False), "capture": Thing("capture", "eth0-1.pcap"), "dynname": Thing("dynname", "anita.duckdns.org"), "sleeper": Thing("sleeper", "office"), "outrule": Thing("outrule", "deny out 25"),
    "country": Thing("country", "cn", only=False), "locked": Thing("locked", "archive", open=True, own=False, auto=False, fresh=False), "virusfile": Thing("virusfile", "/srv/bad.exe", what="Eicar"),
    "changedfile": Thing("changedfile", "/etc/passwd"), "owncert": Thing("owncert", "printer.home", days=20), "secret": Thing("secret", "router"), "armor": Thing("armor", "/usr/sbin/cupsd", mode="enforce"),
    "usb": Thing("usb", "Keyboard", blocked=True), "kernel": Thing("kernel", "6.12.1-amd64", running=False, next=False), "tunable": Thing("tunable", "vm.swappiness", own=True), "module": Thing("module", "floppy", busy=False),
    "raid": Thing("raid", "data"), "volgroup": Thing("volgroup", "store"), "lvolume": Thing("lvolume", "store/films", folder="/srv/films"), "pool": Thing("pool", "tank", fs="zfs", folder="/srv/tank"),
    "vault": Thing("vault", "nightly"), "wholecopy": Thing("wholecopy", "/var/backups/whole/a.iso"), "logrule": Thing("logrule", "jpp-app", mine=True), "onfile": Thing("onfile", "inbox"),
    "webapp": Thing("webapp", "words.example.com", app="wordpress", url="http://words.example.com"), "gitsite": Thing("gitsite", "shop.example.com"), "apachesite": Thing("apachesite", "shop.example.com", on=True),
    "otherdb": Thing("otherdb", "mongo", running=True), "sync": Thing("sync", "pictures", folder="/srv/pictures"), "cloud": Thing("cloud", "store"), "iscsi": Thing("iscsi", "iqn.2026-01.test:vault", disk="sdb"),
    "iscsigiven": Thing("iscsigiven", "vault"), "ldapperson": Thing("ldapperson", "olga"), "ldapgroup": Thing("ldapgroup", "cooks"), "recording": Thing("recording", "1.cast", person="ravi"), "envvar": Thing("envvar", "LANG", whose="everybody"),
    "vm": Thing("vm", "web2", on=True, state="running"), "vmsnap": Thing("vmsnap", "first", vm="web2"), "iso": Thing("iso", "debian.iso", path="/var/lib/libvirt/images/debian.iso"), "lxc": Thing("lxc", "test1", on=True),
    "vpndevice": Thing("vpndevice", "anita-phone"), "lease": Thing("lease", "02:00:00:00:77:02", ip="192.168.77.50", host="tablet", on=False), "dnsname": Thing("dnsname", "printer.home"),
    "blockedsite": Thing("blockedsite", "example.com"), "share_net": Thing("share_net", "eth1"), "forward": Thing("forward", "8088/tcp", ip="10.0.0.9", port="80"), "proxysite": Thing("proxysite", "example.com"),
    "mailbox": Thing("mailbox", "anita@example.com", on=True), "mailname": Thing("mailname", "info@example.com"), "mailsender": Thing("mailsender", "bad@example.net"), "mail": Thing("mail", "ben@example.net"),
    "printer": Thing("printer", "Office", on=True, waiting=1), "printjob": Thing("printjob", "7", printer="Office"), "balanced": Thing("balanced", "10.0.0.5", group="shop", on=True), "standby": Thing("standby", "web2"),
    "node": Thing("node", "web1", paused=False), "kubeapp": Thing("kubeapp", "shop", app="Deployment"), "swarmnode": Thing("swarmnode", "web1", paused=False), "swarmapp": Thing("swarmapp", "shop"),
    "hook": Thing("hook", "deploy"), "watched": Thing("watched", "web1", on=True), "watchedweb": Thing("watchedweb", "example.com", on=True), "watcheddevice": Thing("watcheddevice", "switch1", on=True), "farlog": Thing("farlog", "web1"),
    "card": None, "job": Thing("job", "sites.add"),
    "site": Thing("site", "shop"), "web": Thing("web", "nginx"), "cert": Thing("cert", "shop.example.com"), "domain": Thing("domain", "shop.example.com", site="shop"), "visit": Thing("visit", "10.0.0.9", line="10.0.0.9 - - [x] y"),
    "dbserver": Thing("dbserver", "mariadb", title="MariaDB"), "database": Thing("database", "shopdb", server="mariadb"), "table": Thing("table", "orders", database="shopdb", server="mariadb"),
    "dbuser": Thing("dbuser", "anitadb", server="mariadb", locked=False), "dbbackup": Thing("dbbackup", "/var/lib/jpp/databases/shopdb.sql.gz", title="shopdb.sql.gz"),
    "file": Thing("file", "/srv/a.txt", wish=[]), "folder": Thing("folder", "/srv/x", wish=[]), "packed": Thing("packed", "/srv/x.zip", wish=[]), "files": Thing("files", "/srv", title="2 things", paths=["/srv/a", "/srv/b"], wish=[]),
    "here": Thing("here", "/srv", wish=[]), "trashed": Thing("trashed", "a.txt", row=("/t/a.txt", "/srv/a.txt", 1)), "share": Thing("share", "public", folder="/srv/public"), "mounted": Thing("mounted", "/mnt/nas"),
    "person": Thing("person", "anita", locked=False), "admin": Thing("admin", "root"), "group": Thing("group", "developers"), "key": Thing("key", "anita", key="ssh-ed25519 AAAA anita@pc"), "role": Thing("role", "anita", role="viewer"),
    "app": Thing("app", "grafana", running=True), "image": Thing("image", "redis:7", named=True), "group_of_apps": Thing("group_of_apps", "/srv/x/compose.yaml", title="x", running=True), "volume": Thing("volume", "pgdata"),
    "netcard": Thing("netcard", "eth0", on=True), "address": Thing("address", "10.0.0.9"), "port": Thing("port", "8443", program="nginx"), "dnsserver": Thing("dnsserver", "10.0.0.1"), "server": Thing("server", "web1", host="10.0.0.9"),
    "rule": Thing("rule", "allow 8443/tcp", on=True, ip="10.0.0.9"), "blocked": Thing("blocked", "10.0.0.9", on=True), "banned": Thing("banned", "10.0.0.9"), "ssh": Thing("ssh", "ssh", password=True, root=False),
    "login": Thing("login", "anita", ip="10.0.0.9", line="anita 10.0.0.9"), "update": Thing("update", "openssl", security=True), "change": Thing("change", "Made a site", entry={}, who="anita", ip="10.0.0.9", when="29 Dec", undo=["true"], command="true"),
    "running": Thing("running", "9", program=liveview.Program(9, 1, "root", 0, "nginx", "nginx", "nginx"), wish=[]), "live": Thing("live", "Live view", wish=[]),
    "service": Thing("service", "nginx"), "process": Thing("process", "1", program="init", unit="init.scope"), "disk": Thing("disk", "/data", dev="/dev/vdb1", folder="/data", fs="ext4"), "swap": Thing("swap", "/swapfile", on=True),
    "package": Thing("package", "bash"), "source": Thing("source", "0", title="Debian", on=True), "logline": Thing("logline", "Dec 29 14:30:05 vm nginx: can't open file", when="Dec 29 14:30:05", who="nginx", said="can't open file"),
    "pinned": Thing("pinned", "firewall.status", title="Firewall"), "farserver": Thing("farserver", "web1"), "foundhere": Thing("foundhere", "/srv", wish=[]), "trashes": Thing("trashes", "2 things", rows=[("/t/a.txt", "/srv/a.txt", 1)]),
    "trashhere": Thing("trashhere", "Trash", wish=[]),
    "backup": Thing("backup", "nightly"), "snapshots": Thing("snapshots", "snapshots"), "copy": Thing("copy", "/backup/x", of="nightly"), "saved": Thing("saved", "/var/lib/jpp/x"), "alert": Thing("alert", "nginx", what="service"),
}


class Job:
    def __init__(self, kind="cron", on=True):
        self.kind, self.on = kind, on


THINGS.update(kubespace=Thing("kubespace", "shop", own=False), kubesetting=Thing("kubesetting", "secret shop"), kubecron=Thing("kubecron", "nightly", off=False), kubedisk=Thing("kubedisk", "shop-data"), kubechart=Thing("kubechart", "web"),
              runner=Thing("runner", "shop", unit="actions.runner.shop.service"), cloudname=Thing("cloudname", "www A", id="1", domain="example.com"), alertrule=Thing("alertrule", "disk-full"), hotspot=Thing("hotspot", "Guests"),
              desk=Thing("desk", "anita"), dcperson=Thing("dcperson", "olga", off=False), dcgroup=Thing("dcgroup", "Cooks", own=False))
THINGS["task"] = Thing("task", "nightly", job=Job())
THINGS.update(dbquestion=Thing("dbquestion", "sales"), dbfiles=Thing("dbfiles", "/var/backups/jpp/databases/files/a"))


class Clicks(unittest.TestCase):
    def tearDown(self):
        theme.characters("square")

    def test_list_click_chooses_and_double_click_picks(self):
        names = ["anita", "bert", "carla", "dirk"]
        a = app()
        a.choose("People", names)                                   # draws it once, and has no keys
        y, x = find(a, "carla")

        def after(*clicks, enter=False):
            b = app(keys=[k for c in clicks for k in c] + (["\n"] if enter else []))
            return b.choose("People", names)
        self.assertIsNone(after(code("left", y, x)))                # one click opens nothing
        self.assertEqual(after(code("left", y, x), enter=True), 2)  # it chose the line
        self.assertEqual(after(code("left", y, x), code("left", y, x)), 2)
        self.assertIsNone(after(code("left", y, x), code("left", y - 1, x)))        # two lines, so no double click

    def test_right_click_has_the_line_under_the_mouse(self):
        names = ["anita", "bert", "carla"]
        a = app()
        a.choose("People", names)
        y, x = find(a, "bert")
        b = app(keys=code("right", y, x) + code("right", 1, 1))
        seen = []
        b.context = lambda thing, title="", at=0: seen.append((thing, title, at))
        b.choose("People", names, things=[Thing("person", n) for n in names])
        self.assertEqual(seen, [(Thing("person", "bert"), "People", 1), (None, "People", 1)])

    def test_old_style_mouse_codes(self):
        a = app(keys=list("\x1b[M" + chr(32 + 2) + chr(32 + 10 + 1) + chr(32 + 5 + 1)))
        self.assertEqual((a.getkey(), a.getclick()), ("mouse", (5, 10, "right")))

    def test_page_click_chooses_a_line_and_double_click_opens_it(self):
        text = Text("Name\n----\nanita\nbert")
        text.things = {2: Thing("person", "anita"), 3: Thing("person", "bert")}
        a = app()
        a.page("People", text)
        y, x = find(a, "bert")
        for keys, opened, asked in ((code("left", y, x), [], []), (code("left", y, x) + ["\n"], ["bert"], []), (code("left", y, x) * 2, ["bert"], []),
                                    (code("right", y, x), [], ["bert"]), (code("right", y + 4, x), [], [None]), (code("left", y - 2, x) * 2, [], [])):
            b, did, menu = app(keys=keys), [], []
            b.open_thing = lambda t, title="", at=0: did.append(t.name)
            b.context = lambda t, title="", at=0: menu.append(t and t.name)
            b.page("People", text)
            self.assertEqual((did, menu), (opened, asked), keys)

    def test_text_keeps_its_things(self):
        t = Text("a\nb")
        t.things = {1: Thing("person", "b")}
        more = "## Title\n\n" + t + "\nlast"
        self.assertEqual(about(more.things, 3), Thing("person", "b"))
        self.assertIsNone(about(more.things, 0))

    def run_home(self, size, keys, ends=True):
        """The main loop, until the keys are used up."""
        b = app(*size, keys=keys)
        b.scr.ends = ends
        b.asked = []
        b.context = lambda t, title="", at=0: b.asked.append(t and t.name)
        with self.assertRaises(SystemExit):
            b.loop()
        return b

    def test_home_click_chooses_a_card(self):
        for size in ((24, 80), (45, 160)):
            a = app(*size)
            a.draw()
            y, x = find(a, "NETWORK")
            one, two = code("left", y, x), code("left", y, x) * 2
            b = self.run_home(size, one)
            self.assertEqual((len(b.stack), b.stack[0].items[b.stack[0].sel].title), (1, "Network"))
            self.assertEqual(self.run_home(size, one + ["\n"]).stack[-1].crumbs[-1], "Network")
            self.assertEqual(self.run_home(size, two).stack[-1].crumbs[-1], "Network")
            b = self.run_home(size, code("right", y, x) + code("right", size[0] - 2, 1))
            self.assertEqual((b.asked, len(b.stack)), (["Network", None], 1))


class Popup(unittest.TestCase):
    def tearDown(self):
        theme.characters("square")

    LINES = [("Restart", ""), ("Stop", "\u2020"), ("A line that is really much longer than all of the others here", "\u2021")] + [(f"Job {n}", "") for n in range(6)] + [("More jobs...", "")]

    def test_fits_every_window_wherever_the_mouse_is(self):
        for rows, cols in SIZES:
            for corners in ("round", "plain"):
                for y, x in ((0, 0), (rows - 1, cols - 1), (rows // 2, cols // 2), (rows - 1, 0), (0, cols - 1)):
                    a = app(rows, cols, keys=["\x1b"])
                    theme.characters(corners)
                    self.assertIsNone(a.popup(y, x, "nginx with quite a long name for a title, too long for a small window", self.LINES))
                    self.assertIn("Restart", a.scr.text())
                    if rows > 18:
                        self.assertIn("More jobs...", a.scr.text())

    def test_keys(self):
        for keys, want in ((["\n"], 0), (["m", "\n"], 9), (["s", "\n"], 1), (["\x1b"], None), (["j", "j", "\n"], 4)):
            self.assertEqual(app(keys=keys).popup(5, 5, "nginx", self.LINES), want, keys)

    def test_clicks(self):
        a = app(keys=["\x1b"])
        a.popup(5, 5, "nginx", self.LINES)
        y, x = find(a, "Stop")
        self.assertEqual(app(keys=code("left", y, x)).popup(5, 5, "nginx", self.LINES), 1)
        b = app(keys=code("left", 1, 70))
        self.assertIsNone(b.popup(5, 5, "nginx", self.LINES))
        self.assertFalse(b.waiting)
        b = app(keys=code("right", 1, 70))                          # a menu for something else
        self.assertIsNone(b.popup(5, 5, "nginx", self.LINES))
        self.assertEqual((b.getkey(), b.getclick()), ("mouse", (1, 70, "right")))


LEFT, RIGHT, ERASE = list("\x1b[D"), list("\x1b[C"), ["\x7f"]


class TypedKeys(unittest.TestCase):
    def test_every_area_opens_with_the_key_on_its_box(self):
        for n, name in enumerate([a["name"] for a in spec.BOXES] + ["Favorites"], 1):
            a = app()
            a.stack = [a.home()]
            a.handle_text(str(n))
            self.assertEqual(a.stack[-1].crumbs[-1] if a.stack[1:] else None, name)


class OnlyEsc(unittest.TestCase):
    """The left arrow and Backspace never leave a screen."""

    def test_cards(self):
        a = app(keys=["3", "3"] + LEFT * 3 + ERASE + ["1"] + LEFT * 3 + ERASE)
        a.scr.ends = True
        with self.assertRaises(SystemExit):
            a.loop()
        self.assertEqual(a.stack[-1].crumbs, ["j++", "Apps and websites", "Containers", "Running apps"])
        self.assertEqual(a.stack[-1].sel, 1)
        a.scr = Layers(24, 80, ["\x1b"])
        a.scr.ends = True
        with mock.patch.object(a, "_next", lambda *_: ""), self.assertRaises(SystemExit):
            a.loop()
        self.assertEqual(a.stack[-1].crumbs, ["j++", "Apps and websites", "Containers"])

    def test_lists_questions_and_menus(self):
        back = LEFT + ERASE + LEFT
        self.assertEqual(app(keys=back + ["\n"]).choose("Pick", ["one", "two"]), 0)
        self.assertEqual(app(keys=back + ["\n"]).popup(5, 5, "nginx", [("Start", ""), ("Stop", "")]), 0)
        self.assertEqual(app(keys=back + ["a", "b"] + LEFT + ["\n"]).ask("Name?"), "ab")
        self.assertTrue(app(keys=back + ["y"]).confirm("Go?", ["It starts."], 1))
        a = app(keys=back + ["x", "\n"])
        a.page("Logs", "one\ntwo")
        self.assertEqual(a.pending, "x")

    def test_folders(self):
        from jpp import files
        with mock.patch("curses.raw"), mock.patch("curses.noraw"), mock.patch("curses.cbreak"):
            self.assertEqual(files.pick(app(keys=LEFT + ERASE + ["\n"]), "folder"), files.os.path.expanduser("~"))


class Pointer(unittest.TestCase):
    """Left and Right move the pointer in what is typed. Only Backspace deletes."""

    # "shp", twice left, "x", Backspace, "o" ... : every step is used once
    KEYS = list("shp") + LEFT + list("xy") + ERASE * 2 + ["o"] + LEFT * 9 + ["my"[0], "my"[1]] + RIGHT * 9 + ["2"]
    TEXT = "myshop2"

    def test_main_box(self):
        a = app(keys=self.KEYS + ["\n"])
        a.scr.ends, said = True, []
        with mock.patch.object(a, "handle_text", lambda line: (said.append(line), setattr(a, "buf", ""))), self.assertRaises(SystemExit):
            a.loop()
        self.assertEqual((said, a.stack[-1].sel), ([self.TEXT], 1))

    def test_the_other_boxes(self):
        self.assertEqual(app(keys=self.KEYS + ["\n"]).ask("Name?"), self.TEXT)
        self.assertEqual(app(keys=self.KEYS + ["\n"]).ask("Password?", secret=True), self.TEXT)
        self.assertEqual(app(keys=["\t"] + LEFT * 2 + ERASE + ["\n"]).ask("Port?", "8080"), "880")
        self.assertEqual(app(keys=self.KEYS + ["\n"]).choose("Sites", ["shop", "myshop2", "shp"]), 1)
        with mock.patch("jpp.ui.time.monotonic", itertools.count().__next__):            # Enter counts after a moment
            self.assertTrue(app(keys=self.KEYS + ["\n"]).confirm("Delete it?", ["All."], 2, name=self.TEXT))
        for show in (lambda a: a.page("Logs", "one"), lambda a: a.choose("Sites", ["one"])):
            a = app(keys=self.KEYS + ["\n"])
            show(a)
            self.assertEqual(a.pending, self.TEXT)

    def test_folders(self):
        from jpp import files
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as top, mock.patch("curses.raw"), mock.patch("curses.noraw"), mock.patch("curses.cbreak"):
            os.makedirs(f"{top}/shop")
            a = app(keys=list(f"{top}/sp") + LEFT + list("hxo") + LEFT + ERASE + RIGHT * 5 + ["\n", "\n"])
            self.assertEqual(files.pick(a, "folder"), f"{top}/shop")

    def test_where_the_pointer_is_drawn(self):
        a = app()
        spots = []
        with mock.patch.object(a.scr, "move", lambda y, x: spots.append(x), create=True), mock.patch("curses.curs_set"):
            for typed in ("abc", "long " * 40):
                for back in (0, 1, 3, 120):
                    a.back, a.buf = back, typed
                    a.draw()
                    row = a.scr.lines()[-3]
                    self.assertEqual(len(row), 79, row)
                    here = row[spots[-1]]
                    if back in (1, 3):
                        self.assertEqual(here, typed[-back])
                    self.assertTrue(4 < spots[-1] < 78, spots[-1])


class Together(unittest.TestCase):
    def test_two_clicks_in_one_go(self):
        """Over a slow line ncurses reads both clicks at once, says so once, and gives the newest first."""
        a = app(keys=[curses.KEY_MOUSE, "x"])
        a.scr.ends = True
        there = [(0, 7, 4, 0, curses.BUTTON1_PRESSED), (0, 7, 4, 0, curses.BUTTON1_PRESSED), (0, 9, 2, 0, curses.BUTTON3_PRESSED)]
        with mock.patch("curses.getmouse", side_effect=there + [curses.error]):
            got = []
            while (k := a.getkey()) == "mouse":
                got.append(a.getclick())
        self.assertEqual((got, k), ([(2, 9, "right"), (4, 7, "click"), (4, 7, "double")], "x"))


class Releases(unittest.TestCase):
    def test_every_release_is_asked_for(self):
        """After a signal of the mouse that wasn't asked for, ncurses waits without an end, and the screen stands still."""
        for n in (1, 2, 3):
            for kind in ("PRESSED", "RELEASED"):
                self.assertTrue(ui.BUTTONS & getattr(curses, f"BUTTON{n}_{kind}"))
            self.assertFalse(ui.BUTTONS & getattr(curses, f"BUTTON{n}_CLICKED"))


class Menus(unittest.TestCase):
    def entries(self, kind, ui=None):
        ui = ui or QuietApp()
        ui.stack = [ui.home()]
        t = THINGS[kind]
        if kind == "card":
            return [e for n in range(1, len(ui.stack[0].items)) for e in menus.jobs_for(ui, ui.card_thing(n))]
        return menus.jobs_for(ui, t)

    def test_every_kind_has_a_menu(self):
        self.assertEqual(set(menus.MENUS), set(THINGS))
        with mock.patch.object(system, "is_active", return_value="active"), mock.patch.object(system, "failed_services", return_value=[]):
            for kind in THINGS:
                found = self.entries(kind)
                self.assertTrue(found, kind)
                labels = [e.label for e in found]
                if kind != "card":
                    self.assertEqual(len(labels), len(set(labels)), (kind, labels))
                    self.assertLessEqual(len(found), 11, (kind, labels))
                for e in found:
                    self.assertLessEqual(len(e.label), 44, (kind, e.label))
                    self.assertTrue(callable(e.does) or e.does in ACTIONS, (kind, e.label, e.does))

    def test_only_what_fits(self):
        with mock.patch.object(system, "client_ip", return_value="10.0.0.9"):
            self.assertNotIn("Block it", [e.label for e in self.entries("address")])            # nobody blocks themselves
        with mock.patch.object(system, "client_ip", return_value="10.0.0.1"):
            self.assertIn("Block it", [e.label for e in self.entries("address")])
        ui = QuietApp()
        for can, has in (("yes", True), ("no", False)):
            facts = {"ActiveState": "active", "CanReload": can}
            with mock.patch.object(system, "show_unit", return_value=facts), mock.patch.object(system, "is_enabled", return_value="enabled"), mock.patch.object(system, "failed_services", return_value=[]):
                labels = [e.label for e in menus.jobs_for(ui, Thing("service", "cron"))]
                self.assertEqual("Reload settings" in labels, has)
                self.assertEqual(labels[:2], ["Restart", "Stop"])
                self.assertFalse([x for x in labels if "Copy" in x or "copy" in x])
        self.assertNotIn("Paste", " ".join(e.label for e in self.entries("here")))
        ui.clip = ("copy", ["/srv/a.txt"])
        self.assertIn("Paste a.txt", [e.label for e in self.entries("here", ui)])

    def test_marks_say_what_the_job_does(self):
        """A dagger in a menu is the same dagger as on the card."""
        for kind in THINGS:
            for e in self.entries(kind):
                if e.does in spec.JOBS and spec.JOBS[e.does]["level"] == 2:
                    self.assertEqual(e.mark, 2, (kind, e.label))

    def test_ask_first(self):
        ui, seen = QuietApp(), []
        ui.run_action = lambda *a: seen.append(ui.must_ask)
        menus.Entry("Move to the Trash", "files.trash", "/srv/a", ask=True).start(ui)
        menus.Entry("Rename", "files.rename", "/srv/a", mark=0).start(ui)
        self.assertEqual((seen, ui.must_ask), ([True, False], False))

    def test_nothing_that_cant_work(self):
        """What the server needs isn't offered to be moved, renamed or thrown away."""
        def labels(kind, name, **more):
            return [e.label for e in menus.jobs_for(QuietApp(), Thing(kind, name, **more))]
        for kind, name in [("folder", "/etc"), ("folder", "/usr"), ("folder", "/root"), ("file", "/etc/passwd")]:
            self.assertFalse({"Cut", "Rename", "Move to the Trash"} & set(labels(kind, name, wish=[])), name)
        for kind, name in [("folder", "/srv/x"), ("file", "/srv/a.txt"), ("folder", "/etc/nginx/old")]:
            self.assertLessEqual({"Cut", "Rename", "Move to the Trash"}, set(labels(kind, name, wish=[])), name)
        self.assertNotIn("Remove the group", labels("group", "sudo"))
        self.assertIn("Remove the group", labels("group", "developers"))

    def test_empty_places(self):
        ui = QuietApp()
        ui.stack = [ui.home()]
        for where in menus.EMPTY:
            for e in menus.of(*menus.EMPTY[where]):
                self.assertTrue(callable(e.does) or e.does in ACTIONS, e.label)
        for job, jobs in menus.ALONE.items():
            ui.running = job
            title, found, where, screen = menus.screen_jobs(ui)
            self.assertEqual(len(found), len(jobs), job)
        ui.running = ""
        for area in spec.AREAS:
            ui.stack = [ui.home(), ui.area_screen(area)]
            self.assertEqual(menus.screen_jobs(ui)[2], area["name"])
            for sub in area["subs"]:
                ui.stack = [ui.home(), ui.area_screen(area), ui.sub_screen(area, sub)]
                title, found, where, screen = menus.screen_jobs(ui)
                self.assertTrue(found)
                self.assertEqual((where, screen), (area["name"], sub["name"]))

    def test_a_change_makes_the_list_again(self):
        ui = QuietApp()
        ui.running = "services.list"

        def change():
            ui.changed = True
            ui.say("Done.")
        with self.assertRaises(Again):
            ui.meanwhile(change, "Services", 4)
        self.assertEqual((ui.after[0], ui.after[1], ui.after[2]), ("Services", 4, "Done."))
        ui.after = None
        ui.meanwhile(lambda: ui.say("Just looked."), "Services", 4)     # nothing changed, so the same list stays
        self.assertIsNone(ui.after)


if __name__ == "__main__":
    unittest.main()
