"""What a search on the home screen finds, and that everything it finds can be opened."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from unittest import mock

from helpers import QuietApp

from jpp import actions, app, backup, lookup, match, system, ui as ui_module
from jpp.actions import ACTIONS
from jpp.things import Thing

PROGRAMS = {"nginx", "service", "docker", "mail", "mariadb", "mysql", "cron", "ssh", "sshd", "time", "find", "install", "file", "git", "smbd", "ufw", "certbot",
            "ls", "top", "htop", "free", "df", "make", "reboot", "ip", "systemctl", "nano", "strace", "id"}


def which(name, path=None, **k):
    return f"/usr/bin/{name}" if name in PROGRAMS else None


class App(QuietApp):
    """Remembers every list it showed, with the message above it."""

    def __init__(self, answers=()):
        self.lists = []
        super().__init__(answers)

    def choose(self, title, items, hint="", status="health", heads=None, start=0, things=None, toggle=None):
        self.lists.append((title, list(items), self.msg, start))
        return super().choose(title, items)


class Search(unittest.TestCase):
    def setUp(self):
        self.names = {}                     # {table: [name, ...]} of what is on this server
        kinds = {"people": "person", "sites": "site", "databases": "database", "containers": "app", "services": "service", "packages": "package", "groups": "group", "machines": "server"}

        def every(ui, table):
            return [({"name": n, "domains": f"{n}.example.com" if table == "sites" else ""}, Thing(kinds[table], n)) for n in self.names.get(table, [])]
        self.ran, self.linux = [], []
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(shutil, "which", which))
            stack.enter_context(mock.patch.object(lookup, "_all", every))
            stack.enter_context(mock.patch.object(App, "run_linux", lambda ui, line: self.linux.append(line)))
            stack.enter_context(mock.patch.object(App, "open_thing", lambda ui, t, title="", at=0: self.ran.append((t.kind, t.name))))
            self.addCleanup(stack.pop_all().close)

    def typed(self, line, answers=(), **said):
        """Type a line on the home screen. said: {job: what it says}; every job is only written down."""
        app = App(answers)

        def job(name):
            def run(ui, target=None, **k):
                self.ran.append((name, target))
                if name in said:
                    ui.say(said[name])
            return run
        self.ran.clear(), self.linux.clear()
        with mock.patch.dict(ACTIONS, {name: job(name) for name in ACTIONS}):
            app.handle_text(line)
        self.place = " > ".join(app.stack[-1].crumbs)
        return app

    def best(self, line, **said):
        """The same, and Enter on the best one of the list."""
        return self.typed(line, [0, None], **said)

    # ---------- one word that is a program too ----------
    def test_one_word_opens_what_jpp_has_for_it(self):
        for word, place in [("docker", "Containers"), ("ssh", "Remote login"), ("mail", "Mail server"), ("mariadb", "Databases"), ("mysql", "Databases"), ("nginx", "Web server"),
                            ("printer", "Printers"), ("https", "HTTPS certificates"), ("certificate", "HTTPS certificates"), ("disk", "Disks and swap"), ("backup", "Backups and snapshots"),
                            ("password", "Passwords"), ("ufw", "Firewall"), ("certbot", "HTTPS certificates"), ("Docker", "Containers")]:
            self.best(word)
            self.assertEqual(self.linux, [], word)
            if word == "ufw":
                self.assertEqual(self.ran, [("fw.show", None)])
            else:
                self.assertTrue(self.place.endswith("> " + place), f"{word}: {self.place} {self.ran}")

    def test_every_sentence_gives_a_list(self):
        """The best job on top, and some close ones to choose from."""
        for line, job in [("add a user called anita", "users.add"), ("open port 80", "fw.open"), ("list databases", "db.list"), ("show the log", None), ("back up the server", "backup.now")]:
            app = self.typed(line, [None])
            self.assertEqual((self.ran, len(app.lists)), ([], 1), line)
            self.assertGreaterEqual(len(app.lists[0][1]), 7, line)
            self.assertLessEqual(len(app.lists[0][1]), 9, line)
            self.best(line)
            self.assertIn(job, (None, self.ran[0][0]), line)

    def test_one_word_starts_the_job_that_shows_it(self):
        for word, job in [("cron", "jobs.list"), ("service", "services.all"), ("users", "users.list"), ("databases", "db.list"), ("time", "sys.time"), ("ip address", "net.ip")]:
            self.best(word)
            self.assertEqual(([j for j, _ in self.ran], self.linux), ([job], []), word)

    def test_a_daemon_never_starts_from_the_search(self):
        real = os.path.exists
        with mock.patch.object(match.os.path, "exists", lambda p: p == "/usr/lib/systemd/system/smbd.service" or real(p)):
            for word in ("nginx", "sshd", "smbd", "cron", "service cron"):
                self.assertNotEqual(match.route(word), "linux", word)

    def test_real_commands_stay_commands(self):
        for line in ["ls", "top", "htop", "free", "df", "make", "reboot", "id", "nano", "strace", "ls -la", "docker ps", "nginx -t", "ip a", "ip address show", "systemctl status nginx", "ssh me@example.com",
                     "service nginx status", "git status"]:
            self.typed(line)
            self.assertEqual(self.linux, [line], line)

    def test_the_program_itself_is_the_last_line(self):
        self.names["packages"] = ["git"]
        app = self.typed("git", [None])
        self.assertIn("Run git", app.lists[0][1][-1])
        self.assertTrue(app.lists[0][1][0].startswith("git "), app.lists[0][1])
        self.typed("git", [len(app.lists[0][1]) - 1])
        self.assertEqual(self.linux, ["git"])

    # ---------- the list stays ----------
    def test_the_list_is_there_again_with_the_reason(self):
        app = self.typed("restart", [1, None], **{"web.restart": "There is no web server yet."})
        self.assertEqual([j for j, _ in self.ran], ["web.restart"])
        self.assertEqual(len(app.lists), 2)
        self.assertEqual((app.lists[1][0], app.lists[1][2], app.lists[1][3]), (app.lists[0][0], "There is no web server yet.", 1))
        self.assertEqual(app.msg, "")                       # read already

    def test_the_slash_list_and_actions_stay_too(self):
        app = self.typed("/restart", [0, None])
        self.assertEqual(len(app.lists), 2)
        app = self.typed("actions", [5, 6, None])
        self.assertEqual((len(app.lists), len(self.ran)), (3, 2))

    def test_a_section_from_the_list_opens(self):
        app = self.typed("/nginx", [0])
        self.assertEqual(len(app.lists), 1)
        self.assertTrue(self.place.endswith("Web server"))

    def test_what_is_typed_on_the_list_goes_on(self):
        app = App([0])
        app.pending = "users"
        app.pick("Search: x", ["one"], [lambda: self.ran.append("one")])
        self.assertEqual((len(app.lists), app.pending), (1, "users"))

    # ---------- names ----------
    def test_the_name_of_a_thing_opens_it(self):
        self.names.update(people=["anita", "jo"], sites=["blog"], databases=["shopdb"], containers=["web1"], groups=["jo", "devs"], services=["foobard"])
        for line, thing in [("anita", ("person", "anita")), ("jo", ("person", "jo")), ("user jo", ("person", "jo")), ("show jo", ("person", "jo")), ("blog", ("site", "blog")), ("open blog", ("site", "blog")),
                            ("blog.example.com", ("site", "blog")), ("database shopdb", ("database", "shopdb")), ("shopdb", ("database", "shopdb")), ("web1", ("app", "web1")), ("app web1", ("app", "web1")),
                            ("group devs", ("group", "devs")), ("foobard", ("service", "foobard")), ("Anita", ("person", "anita"))]:
            self.best(line)
            self.assertEqual(self.ran, [thing], line)

    def test_a_part_of_a_name_gives_a_list(self):
        self.names.update(people=["anita", "anton"], sites=["antique"])
        app = self.typed("anto", [None])
        self.assertEqual(([ln.split()[0] for ln in app.lists[0][1]], self.ran), (["anton"], []))
        app = self.typed("ant", [1, None])
        self.assertEqual([ln.split()[0] for ln in app.lists[0][1][:2]], ["anton", "antique"])
        self.assertEqual((self.ran, len(app.lists)), ([("site", "antique")], 2))

    def test_a_name_that_is_a_word_of_jpp_shows_both(self):
        self.names["sites"] = ["backup"]
        app = self.typed("backup", [None])
        self.assertTrue(app.lists[0][1][0].startswith("backup"))
        self.assertGreater(len(app.lists[0][1]), 2)

    def test_a_job_with_a_name_is_still_that_job(self):
        self.names.update(people=["anita"], sites=["shop"], services=["nginx"])
        for line, job in [("remove user anita", "users.remove"), ("restart nginx", "web.restart"), ("turn off site shop", "sites.toggle")]:
            self.best(line)
            self.assertEqual([j for j, _ in self.ran], [job], line)

    def test_nothing_found_says_so(self):
        app = self.typed("xyzzyq")
        self.assertEqual((app.lists, self.ran), ([], []))
        self.assertIn("didn't find", app.msg)

    def test_a_site_with_the_name_of_a_word(self):
        with mock.patch.object(system, "nginx_sites", lambda: [("second", True, "/x")]):
            found, _ = match.match("turn off site second")
            self.assertTrue(match.sure(found))
            self.assertEqual((found[0][1], match.names_in("turn off site second", found[0][1])[0]), ("sites.toggle", "second"))

    # ---------- what the slash finds first ----------
    def test_whole_words_first(self):
        for word, first in [("port", "Open Ports"), ("user", "Open People and access"), ("security", "Open Security"), ("website", "Open Websites"), ("network", "Open Network"), ("nginx", "Open Web server"),
                            ("firewall", "Open Firewall"), ("backup", "Open Backups and snapshots"), ("certificate", "Open HTTPS certificates")]:
            self.assertEqual(match.find(word, places=True)[0][2], first, word)
        self.assertNotIn("Create a report", [r[2] for r in match.find("port", places=True)])


class Around(unittest.TestCase):
    def test_looking_up_never_asks_for_the_password(self):
        app = App()
        app.msg = "before"

        def refused(ui, q, notes, want):
            self.assertTrue(ui.no_admin)
            ui.say("Docker is off", bad=True)
            raise RuntimeError
        with mock.patch.object(os, "geteuid", lambda: 1000), mock.patch.object(system, "have", lambda *a: True), \
                mock.patch.object(lookup.subprocess, "run", return_value=mock.Mock(returncode=1)), mock.patch.dict("jpp.tables.TABLES", {"people": mock.Mock(fill=refused)}):
            self.assertEqual(lookup._all(app, "people"), [])
        self.assertEqual((app.msg, app.no_admin), ("before", False))

    def test_a_site_by_name_opens_that_site(self):
        app = App([None])
        with mock.patch.object(system, "nginx_sites", lambda: [("blog", True, "/x"), ("shop", True, "/y")]), mock.patch.object(system, "site_values", lambda *a: []), \
                mock.patch.object(actions, "_need_nginx", lambda ui: True):
            actions.sites_all(app, "shop")
        self.assertEqual(app.lists[0][0], "shop: on")

    def test_postgresql_stops_with_its_clusters(self):
        with tempfile.TemporaryDirectory() as d:
            for cluster, how in (("main", "auto"), ("old", "manual")):
                os.makedirs(f"{d}/17/{cluster}")
                open(f"{d}/17/{cluster}/postgresql.conf", "w").close()
                with open(f"{d}/17/{cluster}/start.conf", "w") as f:
                    f.write(f"# auto, manual or disabled\n{how}\n")
            real = system.glob.glob
            with mock.patch.object(system.glob, "glob", lambda p: real(p.replace("/etc/postgresql", d))):
                self.assertEqual(system.with_parts("postgresql"), ["postgresql", "postgresql@17-main"])
        self.assertEqual(system.with_parts("nginx"), ["nginx"])

    def test_a_new_backup_isnt_the_last_one(self):
        """"Back up now" twice in a second: the note of the first one says nothing about the second."""
        with tempfile.TemporaryDirectory() as d, mock.patch.object(backup, "STATUS", d), mock.patch.object(system, "unit_exists", lambda *a: True), \
                mock.patch.object(system, "is_active", lambda *a: "activating"), mock.patch.object(backup.history, "add", lambda *a, **k: None):
            def note(text):
                with open(f"{d}/papers.new", "w") as f:
                    json.dump({"time": time.time(), "ok": True, "message": text}, f)
                os.replace(f"{d}/papers.new", f"{d}/papers.json")
            note("the old one")
            app, looks = App(), []
            app.capture = lambda *a, **k: (0, "")

            def key():
                looks.append(1)
                if len(looks) == 2:
                    note("the new one")
            app.getkey = key
            self.assertTrue(backup.run_now(app, "papers"))
        self.assertIn("the new one", app.msg)

    def test_waits_for_another_apt(self):
        """Debian's own daily updates keep apt busy, and a second apt gives up at once."""
        for line, yes in [("apt-get install -y nginx", True), ("apt-get update -q; X=1 apt-get install -y --no-install-recommends bc", True), (["apt-get", "remove", "-y", "bc"], True), ("dpkg --configure -a", True),
                          ("apt-get -s dist-upgrade", False), ("apt-cache show nginx", False), ("systemctl restart nginx", False), ("apt-get changelog nginx", False), ("sudo apt upgrade", True)]:
            self.assertEqual(system.uses_apt(line), yes, line)
        with tempfile.NamedTemporaryFile() as f:
            with mock.patch.object(system, "APT_LOCKS", (f.name, "/not/there")):
                self.assertFalse(system.apt_busy())
                hold = subprocess.Popen([sys.executable, "-c", f"import fcntl,time; f=open({f.name!r},'a'); fcntl.lockf(f,fcntl.LOCK_EX); print('x',flush=True); time.sleep(60)"], stdout=subprocess.PIPE)
                try:
                    hold.stdout.readline()
                    self.assertTrue(system.apt_busy())
                    said = []
                    self.assertTrue(App().wait_for_apt("apt-get install bc", said.append, longest=1.5))
                    self.assertEqual(len(said), 1)
                    self.assertIn("waits", said[0])
                finally:
                    hold.kill(), hold.wait(), hold.stdout.close()
                self.assertFalse(system.apt_busy())

    def test_a_name_search_draws_nothing(self):
        """A database that can't be asked without the admin password isn't an error of the search."""
        ui, drawn = App(), []
        with mock.patch.object(app.App, "frame", lambda *a, **k: drawn.append(1) or (0, 0, 0)):
            ui.msg, ui.refused = "before", None
            with lookup.quietly(ui):
                ui.refused = "Admin rights weren't given, so nothing was run."
                app.App.fail(ui, "MariaDB gave an error", "x")
                app.App.draw(ui)
        self.assertEqual((drawn, ui.msg, ui.refused, ui.hushed), ([], "before", None, False))

    def test_a_screen_from_a_list_is_never_covered_by_it(self):
        """"What's wrong?" shows a screen of its own. The list or page it was started from has to close."""
        def shows(ui, target=None, **k):
            ui.show(ui_module.Screen(["j++", "What's wrong?"], "", []))
        ui = App([1, 1, 1])
        with mock.patch.dict(ACTIONS, {"services.wrong": shows}):
            ui.pick("found", ["a", "b"], [lambda: None, lambda: ui.run_action("services.wrong")])
            self.assertEqual((len(ui.lists), ui.stack[-1].crumbs[-1], ui.pending), (1, "What's wrong?", None))
            ui.go_back()
            ui.meanwhile(lambda: ui.run_action("services.wrong", "nginx"), "All services", 0)
            self.assertIsInstance(ui.pending, ui_module.Here)
            self.assertTrue(ui.leaving())
            here, ui.pending = list(ui.stack), None
            ui.meanwhile(lambda: ui.say("Restarted."), "All services", 0)
            self.assertIsNone(ui.pending)
            self.assertEqual(ui.stack, here)

    def test_one_moment(self):
        """After a key a timer runs, and every new screen or the next key stops it."""
        app, timers = App(), []
        app.patient = True
        with mock.patch.object(ui_module.signal, "setitimer", lambda which, seconds: timers.append(seconds)):
            for key, wanted in (("enter", [0.0, 0.4]), (None, [0.0])):
                timers.clear()
                app.next_key = lambda k=key: k
                app.getkey()
                self.assertEqual(timers, wanted)
            timers.clear()
            app.frame(["Home"], [])
            self.assertEqual(timers[:1], [0.0])


if __name__ == "__main__":
    unittest.main()
