"""Small faults that were found on a real Debian 13, so they stay away."""
import ast
import glob
import http.client
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import databases, doctor, match, printers, security, servers, spec, steps, storage, system, websites

SLOW = """/usr/sbin/mariadbd, Version: 11.8.6-MariaDB. started with:
Time\t\t    Id Command\tArgument
# Time: 261229  4:06:09
# User@Host: root[root] @ localhost []
# Thread_id: 36  Schema: shop  QC_hit: No
# Query_time: 1.300199  Lock_time: 0.000000  Rows_sent: 1  Rows_examined: 0
# Rows_affected: 0  Bytes_sent: 125
use `shop`;
SET timestamp=1798517169;
select sleep(1.3), "# not a comment";
# User@Host: root[root] @ localhost []
# Query_time: 2.500000  Lock_time: 0.000000  Rows_sent: 1  Rows_examined: 0
SET timestamp=1798517169;
SELECT 1,
 sleep(2.5);
"""
ONE_LINE = "# server_name old.example.com;\nserver { listen 80; server_name shop.example.com www.example.com; root /var/www/shop; location / { try_files $uri =404; } }\n"
USUAL = "server {\n    listen 80;\n    server_name shop.example.com;\n    root /var/www/shop;\n}\n"
REDIS = """Starting redis-server.service - Advanced key-value store...
*** FATAL CONFIG FILE ERROR (Redis 8.0.2) ***
Reading the configuration file, at line 3
>>> 'maxmemory lots'
argument must be a memory value
redis-server.service: Main process exited, code=exited, status=1/FAILURE
"""


class Fixes(unittest.TestCase):
    def test_where_a_disk_may_show_up(self):
        with tempfile.TemporaryDirectory() as folder:
            full = os.path.join(folder, "full")
            os.mkdir(full)
            with open(os.path.join(full, "file"), "w"):
                pass
            for path, good in ((folder + "/new", True), (full, False), (full + "/file", False), ("/dev/vdb", False), ("/data/../etc/x", False),
                               ("/", False), ("data", False), ("/data-that-is-new", True), ("/home", False)):
                self.assertEqual(steps.new_folder(path) is None, good, (path, steps.new_folder(path)))

    def test_the_folder_of_a_disk_that_is_gone(self):
        with mock.patch("builtins.open", mock.mock_open(read_data="UUID=1-2 / ext4 defaults 0 1\nUUID=3-4 /old-disk btrfs defaults,nofail 0 0\n# UUID=5 /unused ext4\n")):
            self.assertIn("isn't connected now", steps.new_folder("/old-disk"))
            self.assertIsNone(steps.new_folder("/unused"))

    def test_a_machine_with_linux_gets_a_modern_network_card(self):
        from jpp import machines
        for file, modern in (("/var/lib/libvirt/images/jpp-debian-13-genericcloud-amd64.qcow2", True), ("/iso/ubuntu-24.04.5-live-server-amd64.iso", True), ("/iso/Win11_25H2_x64.iso", False), ("/debian/web.img", False), ("", False)):
            self.assertEqual("name=linux2022" in machines.install_line("web2", 1024, 1, "network=default", runs=file), modern, file)

    def test_the_newest_version_of_a_small_system(self):
        import io
        from jpp import systems
        there = b"alpine;3.9;amd64;default;1;/a\nalpine;3.25;amd64;default;1;/a\nalpine;edge;amd64;default;1;/a\nalpine;3.26;arm64;default;1;/a\nfedora;45;amd64;cloud;1;/f\nfedora;44;amd64;default;1;/f\n"
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(there)):
            self.assertEqual([systems.newest("alpine", "amd64"), systems.newest("alpine", "arm64"), systems.newest("fedora", "amd64"), systems.newest("fedora", "arm64")], ["3.25", "3.26", "44", None])

    def test_a_command_is_not_the_name_of_a_command(self):
        for line, text in (("run a command every day", None), ("run /srv/tidy.sh every night", "/srv/tidy.sh"), ("run something every week", None)):
            self.assertEqual(match.names_in(line, "jobs.add")[1].get("text"), text, line)
        self.assertEqual(match.names_in("run uptime on all servers", "servers.run")[1].get("text"), "uptime")

    def test_remote_login_survives_a_reload_when_systemd_holds_the_port(self):
        with mock.patch.object(system, "ssh_service", lambda: "ssh"):
            for state, word in (("active", "try-restart ssh"), ("inactive", "try-reload-or-restart ssh")):
                with mock.patch.object(system, "is_active", lambda name, state=state: state):
                    self.assertIn(word, security.ssh_again("try-reload-or-restart")[1])

    def test_the_slow_query_log_of_new_and_old_versions(self):
        self.assertEqual(databases.slow_ones(SLOW), [(2.5, "SELECT 1,  sleep(2.5);"), (1.300199, 'select sleep(1.3), "# not a comment";')])

    def test_a_site_on_one_line(self):
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
            f.write(ONE_LINE)
            f.flush()
            self.assertEqual(system.site_values(f.name, "server_name"), ["shop.example.com", "www.example.com"])
            self.assertEqual(system.site_values(f.name, "root"), ["/var/www/shop"])
        self.assertEqual(websites.server_names(ONE_LINE, lambda n: n + ["new.example.com"]), ONE_LINE.replace("www.example.com;", "www.example.com new.example.com;"))
        line = f"include {websites.OWN}/shop/*.conf;"
        for text, wanted in ((ONE_LINE, f"www.example.com; {line} root"), (USUAL, f"    server_name shop.example.com;\n    {line}\n    root")):
            with mock.patch.object(websites, "read", lambda ui, path, text=text: text):
                self.assertIn(wanted, websites.included(None, ("shop", True, "/x")))

    def test_the_newest_visit_of_all_sites_comes_last(self):
        text = "\n".join(f'10.0.0.{n} - - [{day}:{clock} +0000] "GET /{n} HTTP/1.1" 200 5 "-" "curl"' for n, day, clock in
                         [(3, "02/Jan/2027", "09:00:01"), (4, "02/Jan/2027", "09:00:05"), (1, "30/Dec/2026", "23:00:00"), (2, "02/Jan/2027", "08:59:59")])
        with mock.patch.object(websites, "log_text", lambda ui, kind, n: text):
            self.assertEqual([v[5] for v in websites.visits(None)], ["/1", "/2", "/3", "/4"])

    def test_what_did_not_answer(self):
        self.assertIn("isn't a web server", system.no_answer(http.client.BadStatusLine("SSH-2.0")))
        self.assertIn("DNS servers don't answer", system.no_answer(socket.gaierror(socket.EAI_AGAIN, "x")))
        self.assertIn("isn't known", system.no_answer(socket.gaierror(socket.EAI_NONAME, "x")))

    def test_a_mistake_in_the_settings_of_redis(self):
        look = doctor.Look()
        look.service, look.unit = "redis-server", {"ExecStart": "/usr/bin/redis-server /etc/redis/redis.conf"}
        look.read = lambda path: "a 1\nb 2\nmaxmemory lots\n"
        with mock.patch.object(doctor.configs, "last_working", lambda path: None):
            found = doctor.bad_config(look, REDIS * 5)
        self.assertIn("on line 3: argument must be a memory value", found.cause)
        self.assertLess(len(found.seen.splitlines()), 6)

    def test_a_program_that_may_not_be_started_has_one_reason(self):
        found = [doctor.Finding("permission", "a", seen="x.service: Failed at step EXEC spawning /srv/x: Permission denied"), doctor.Finding("exec", "b", seen="status=203/EXEC")]
        self.assertEqual([f.key for f in doctor._tidy(found)], ["exec"])

    def test_the_name_of_a_job_starts_that_job(self):
        for area, screen, o in spec.every():
            if " " not in o["label"] or area is spec.SETTINGS:          # shorter names, which only count in there
                continue
            with self.subTest(o["label"]):
                self.assertEqual(match.route(o["label"]), "job")
                found, _ = match.match(o["label"])
                same = {r[1] for r in match.named(o["label"])}
                self.assertIn(o["action"], same)
                self.assertTrue(found and {r[1] for r in found} <= same)

    def test_sentences_that_went_wrong(self):
        for line, action in [("search for file report", "files.find"), ("search inside files", "files.text"), ("sudo rules", "admin.rules"), ("sudo log", "admin.log"),
                             ("add a person called back", "users.add")]:
            with self.subTest(line):
                self.assertEqual(match.route(line), "job")
                self.assertEqual(match.match(line)[0][0][1], action)
        self.assertEqual(match.names_in("add a person called back", "users.add")[0], "back")
        self.assertEqual(match.route("sudo ls"), "linux")

    def test_installing_never_opens_a_blue_screen(self):
        from jpp import steps
        ran = []
        ui = mock.Mock(sure=lambda *a: True, interactive=lambda cmd, **k: ran.append(cmd))
        with mock.patch.object(steps.system, "have", lambda *a: False), mock.patch.object(steps.system, "installed", lambda *a: False):
            steps.need(ui, "krb5-user", "why")
        self.assertIn("DEBIAN_FRONTEND=noninteractive", ran[0])

    def test_a_job_with_a_mark_asks_first(self):
        """The mark behind a job says that it asks "Are you sure?" before it changes something."""
        levels = {o["action"]: o["level"] for _, _, o in spec.every()}
        for file in glob.glob(os.path.join(os.path.dirname(spec.__file__), "*.py")):
            with open(file) as f:
                parts = ast.parse(f.read()).body
            for fn in parts:
                jobs = [d.args[0].value for d in getattr(fn, "decorator_list", []) if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "action"]
                if not any(levels.get(j) for j in jobs) or re.search(r"\.(confirm|sure)\(", ast.unparse(fn)):
                    continue
                for c in ast.walk(fn):
                    if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "carry_out":
                        self.assertNotIn(("ask", "False"), [(k.arg, ast.unparse(k.value)) for k in c.keywords], jobs)

    def test_going_up_from_an_empty_path_ends(self):
        """A form asks this before anything is filled in."""
        import signal
        from jpp import steps
        signal.alarm(5)
        try:
            with mock.patch.object(steps.os, "geteuid", lambda: 1000):
                steps.needs_admin("", "notes", "no/such/thing", "/no/such/thing")
            self.assertEqual(steps.nearest("/no/such/thing"), "/")
        finally:
            signal.alarm(0)

    @unittest.skipIf(sys.version_info < (3, 12), "an older Python finds these by itself")
    def test_debian_12_can_read_the_program(self):
        """Its Python 3.11 wants other quotes inside the {} of an f-string, and no backslash there."""
        import tokenize
        wrong = []
        for file in sorted(glob.glob(os.path.join(os.path.dirname(match.__file__), "*.py"))):
            around, brackets = [], []
            with open(file, "rb") as f:
                for t in tokenize.tokenize(f.readline):
                    if t.type in (tokenize.STRING, tokenize.FSTRING_START, tokenize.FSTRING_MIDDLE):
                        outside = around[:-1] if t.type == tokenize.FSTRING_MIDDLE else around          # the quotes of the texts this one stands in
                        if any(q in t.string for q in outside) or outside and "\\" in t.line[t.start[1]:t.end[1]] and t.start[0] == t.end[0]:
                            wrong.append(f"{os.path.basename(file)}:{t.start[0]} {t.string[:40]}")
                    if t.type == tokenize.FSTRING_START:
                        around.append(t.string.lstrip("rRbBfFuU")[:1] if not t.string.endswith(('\"\"\"', "\'\'\'")) else t.string[-3:])
                    elif t.type == tokenize.FSTRING_END:
                        around.pop()
        self.assertEqual(wrong, [])


class Zfs(unittest.TestCase):
    """Debian builds ZFS on the server itself, for every kernel whose headers are there."""
    OLD, NEW = "6.12.122+deb13-amd64", "6.12.124+deb13-amd64"

    def try_it(self, release, built=(), have=False, known=None, added=(True, "")):
        said, asked = [], []
        ui = mock.Mock()
        ui.say = lambda text, bad=False: said.append(text)

        def look(ui, *cmd, root=False, **_):
            if cmd[0] == "uname":
                return True, release + "\n"
            if cmd[0] == "modprobe":
                return added
            return True, "  Candidate: " + ("6.12.124-1" if known is None or cmd[2] in known else "(none)") + "\n"
        with mock.patch.multiple(storage, look=look, need=lambda ui, package, *a, **b: asked.append(package.split()) or True, read=lambda *a: "main contrib"), \
                mock.patch.multiple(system, have=lambda p: have, installed=lambda p: False), mock.patch.object(storage.glob, "glob", return_value=[f"/lib/modules/{k}/updates/dkms/zfs.ko.xz" for k in built]), \
                mock.patch.object(storage.os.path, "exists", return_value=True), mock.patch.object(storage.os.path, "isdir", return_value=False):
            return storage.zfs_here(ui), asked, " ".join(said)

    def test_it_stays_after_the_next_kernel(self):
        for release, kind in ((self.OLD, "amd64"), ("6.1.0-38-amd64", "amd64"), ("6.12.122+deb13-cloud-arm64", "cloud-arm64"), ("6.12.122+deb13-rt-amd64", "rt-amd64"), ("6.16.3+deb13-amd64", "amd64")):
            ok, asked, _ = self.try_it(release)
            self.assertTrue(ok)
            self.assertEqual(asked[0][2:], [f"linux-headers-{release}", f"linux-headers-{kind}"])
        self.assertEqual(self.try_it("6.18.44-own-build")[1][0][2:], ["linux-headers-6.18.44-own-build"])      # not a kernel of Debian

    def test_the_newer_kernel_has_it_already(self):
        ok, asked, said = self.try_it(self.OLD, built=[self.NEW], have=True)
        self.assertFalse(ok or asked)
        self.assertIn("Restart the server", said)
        self.assertEqual(len(self.try_it(self.NEW, built=[self.OLD], have=True)[1]), 1)                         # only the older one has it: build it for this one

    def test_no_files_for_a_very_old_kernel(self):
        ok, asked, said = self.try_it("6.12.43+deb13-amd64", known=["linux-headers-amd64"])
        self.assertFalse(ok or asked)
        self.assertIn("Install all updates", said)
        self.assertTrue(self.try_it(self.OLD, known=[])[0])                                                     # apt has no lists yet: they come with the installation

    def test_secure_boot(self):
        ok, _, said = self.try_it(self.NEW, added=(False, "modprobe: ERROR: could not insert 'zfs': Key was rejected by service"))
        self.assertFalse(ok)
        self.assertIn("Secure Boot", said)


class PrintService(unittest.TestCase):
    """CUPS answers nobody while it waits for others itself, right after a new printer."""
    def ask(self, answers, state="active"):
        said, waits, clock = [], [], [0]
        ui = mock.Mock()
        ui.say = lambda text, bad=False: said.append((text, bad))

        def look(ui, *cmd, timeout=None, **_):
            if cmd[0] == "systemctl":
                return state == "active", state + "\n"
            waits.append(timeout)
            clock[0] += timeout - 1
            return answers.pop(0)
        with mock.patch.object(printers, "look", look), mock.patch.object(system, "have", lambda p: True), \
                mock.patch.object(system, "rest", lambda s: clock.__setitem__(0, clock[0] + s)), mock.patch.object(printers.time, "monotonic", lambda: clock[0]):
            try:
                rows = printers.printers(ui)
            except printers.Stop:
                rows = None
        return rows, said, waits

    def test_it_waits(self):
        fine = (True, "printer Office is idle.  enabled since now\nsystem default destination: Office\ndevice for Office: ipp://x/\n")
        for state in ("active", "activating"):                      # activating: it starts again after a crash
            rows, said, waits = self.ask([(False, ""), (False, "lpstat: Connection refused"), fine], state)
            self.assertEqual([r["name"] for r in rows], ["Office"])
            self.assertIn("j++ waits for it", said[0][0])
            self.assertEqual((said[-1], len(waits)), (("", False), 3))
        self.assertEqual(self.ask([fine])[1:], ([], [20]))

    def test_it_says_so_when_it_stays_silent(self):
        for state in ("active", "failed"):
            rows, said, waits = self.ask([(False, "")] * 9, state)
            self.assertIsNone(rows)
            self.assertTrue(said[-1][1] and "doesn't answer" in said[-1][0])
            self.assertEqual(len(waits) > 1, state == "active")
            self.assertLess(sum(waits), 160)


class ColourHelper(unittest.TestCase):
    """CUPS hangs 25 seconds at a time when the system bus doesn't know the account colord yet."""
    LINE = "W [01/Jan/2027:17:49:02 +0000] CreateProfile failed: org.freedesktop.DBus.Error.NoReply:Did not receive a reply."

    def test_found(self):
        look = doctor.Look("cups")
        for line in (self.LINE, "dbus-daemon[518]: [system] Failed to activate service 'org.freedesktop.ColorManager': timed out (service_start_timeout=25000ms)"):
            [f] = doctor.from_text(look, [line])
            self.assertEqual((f.key, f.fixes[0].cmds[0]), ("colours", "systemctl reload dbus"))
        self.assertEqual(doctor.from_text(look, ["W [01/Jan/2027:17:49:02 +0000] CreateProfile failed: org.freedesktop.ColorManager.AlreadyExists:profile id"]), [])

    def test_old_lines_dont_count(self):
        then = time.mktime((2027, 1, 1, 17, 49, 2, 0, 0, -1))
        self.assertTrue(doctor._recent(self.LINE, then - 5))
        self.assertFalse(doctor._recent(self.LINE, then + 5))


class Calls(unittest.TestCase):
    def test_every_call_fits_the_function(self):
        """many(3, "copy", "copies") for a function with two arguments only fails on the day that somebody opens that page."""
        trees = {os.path.basename(p)[:-3]: ast.parse(open(p).read()) for p in glob.glob(os.path.join(os.path.dirname(system.__file__), "*.py"))}
        functions = {(m, n.name): n for m, t in trees.items() for n in t.body if isinstance(n, ast.FunctionDef) and not n.decorator_list}
        wrong, seen = [], 0
        for m, t in trees.items():
            means = {n.name: (m, n.name) for n in t.body if isinstance(n, ast.FunctionDef)}
            modules = {}
            for n in ast.walk(t):
                if isinstance(n, ast.ImportFrom) and n.level:
                    for a in n.names:
                        if n.module:
                            means[a.asname or a.name] = (n.module, a.name)
                        else:
                            modules[a.asname or a.name] = a.name
            for n in ast.walk(t):
                if not isinstance(n, ast.Call) or any(isinstance(a, ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords):
                    continue
                name = None
                if isinstance(n.func, ast.Name):
                    name = means.get(n.func.id)
                elif isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id in modules:
                    name = modules[n.func.value.id], n.func.attr
                f = functions.get(name)
                if not f:
                    continue
                seen += 1
                places = [a.arg for a in f.args.posonlyargs + f.args.args]
                given = set(places[:len(n.args)]) | {k.arg for k in n.keywords}
                if (len(n.args) > len(places) and not f.args.vararg or set(places[:len(places) - len(f.args.defaults)]) - given
                        or not f.args.kwarg and given - set(places) - {a.arg for a in f.args.kwonlyargs}):
                    wrong.append(f"{m}.py:{n.lineno} {f.name}")
        self.assertGreater(seen, 2000)
        self.assertEqual(wrong, [])


class ClosedWindow(unittest.TestCase):
    def test_jpp_ends_when_its_window_is_gone(self):
        """Before, it asked for the next key again and again, with the processor at 100%, for ever."""
        import curses
        import pty
        from jpp import ui
        master, slave = pty.openpty()
        keep = os.dup(0)
        try:
            os.dup2(slave, 0)
            self.assertFalse(ui.window_gone())
            os.close(master)
            self.assertTrue(ui.window_gone())

            class Dead:
                def get_wch(self):
                    raise curses.error("no input")
            app = ui.Ui.__new__(ui.Ui)
            app.scr, app.tick = Dead(), 1000
            Dead.timeout = lambda self, ms: None
            with self.assertRaises(SystemExit):
                app._key()
        finally:
            os.dup2(keep, 0)
            os.close(keep)
            os.close(slave)


class RestartOnMany(unittest.TestCase):
    """systemd refuses a service that was started 5 times in 10 seconds: then the limit is cleared, and it is restarted once more."""

    def run_with(self, result):
        """The script with a pretend systemctl, that refuses until the limit is cleared."""
        with tempfile.TemporaryDirectory() as d:
            with open(d + "/systemctl", "w") as f:
                f.write(f"""#!/bin/sh
echo "$*" >> {d}/log
case "$1" in restart) test -e {d}/free ;; reset-failed) : > {d}/free ;; show) echo {result} ;; is-active) echo active ;; esac
""")
            os.chmod(d + "/systemctl", 0o755)
            p = subprocess.run(["sh", "-c", f"{{ {servers.again('cron')}; }} && systemctl is-active cron"], capture_output=True, text=True, env={"PATH": d + ":" + os.environ["PATH"]})
            return p.returncode, p.stdout.strip(), open(d + "/log").read().splitlines()

    def test_limit_is_cleared(self):
        code, out, did = self.run_with("start-limit-hit")
        self.assertEqual((code, out), (0, "active"))
        self.assertEqual(did.count("restart cron"), 2)

    def test_another_fault_stays_a_fault(self):
        code, out, did = self.run_with("exit-code")
        self.assertNotEqual(code, 0)
        self.assertEqual((out, did.count("restart cron"), "reset-failed cron" in did), ("", 1, False))

    def test_the_line_that_says_most(self):
        said = ["Job for cron.service failed.", "See \"systemctl status cron.service\" and \"journalctl -xeu cron.service\" for details.",
                "To force a start use \"systemctl reset-failed cron.service\"", "followed by \"systemctl start cron.service\" again."]
        self.assertEqual(servers.telling(said, 1), "Job for cron.service failed.")
        self.assertEqual(servers.telling(["Reading package lists...", "E: Unable to locate package soup"], 100), "E: Unable to locate package soup")
        self.assertEqual(servers.telling(["0 errors", "cron is active"], 0), "cron is active")
        self.assertEqual(servers.telling(["one", "two"], 3), "two")

if __name__ == "__main__":
    unittest.main()
