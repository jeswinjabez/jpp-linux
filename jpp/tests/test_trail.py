"""The Linux commands of what was done in j++, for the Linux shell (L)."""
import os
import shlex
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import history, spec, trail
from jpp.app import own_screen
from jpp.steps import ACTIONS, Stop
from test_screens import make

SECRET = "Zebra-Kettle-77"
TYPED = ["mysql -p{s} -e 'select 1'", "mysql -p'{s}' shop", "mysqldump -u root -p{s} shop | gzip", "curl -u anita:{s} http://x/", "curl -su 'anita:{s}' http://x/", "echo {s} | sudo -S ls", "sudo -S ls <<< {s}", "printf '%s' {s} | docker login --password-stdin",
         "echo 'anita:{s}' | sudo chpasswd", "chpasswd <<< 'anita:{s}'", "redis-cli -a {s} ping", "redis-cli -h x --pass {s} ping", "PGPASSWORD={s} psql", "env API_TOKEN={s} x", "x --password {s}", "x --password={s}", "curl -H 'Authorization: Bearer {s}' x",
         "curl 'http://x/?token={s}'", "curl http://anita:{s}@x/", "git clone https://a:{s}@x/r", "smbclient //x/y -U anita%{s}", "openssl enc -pass pass:{s}", "openssl rsa -passin pass:{s}", "docker login -u a -p {s} x", "htpasswd -b /x anita {s}", "htpasswd -nb anita {s}",
         "sshpass -p {s} ssh x", "sshpass -p{s} ssh x", "useradd -p {s} bob", "usermod -p '{s}' bob", "nmcli dev wifi connect x password {s}", "mount -o username=a,password={s} //x /y", "ldapsearch -D x -w {s}", "zip -P {s} a.zip b", "rabbitmqctl add_user anita {s}", "wpa_passphrase home {s}", "7z a -p{s} a.7z b"]
HARMLESS = ["docker run -u 1000:1000 x", "docker run -p 80:80 nginx", "echo hi | cat", "passwd anita", "cat /etc/passwd /etc/hosts", "grep password file.txt", "curl https://x.de:8080/a", "sudo passwd -S -a", "cp -p a b", "journalctl -u ssh -p err", "mysql shop", "unzip -p a.zip b",
            "ls -la /etc | head -5", "sudo apt install nginx", "ssh -p 2222 anita@web1", "mkdir -p /a/b", "ps -u anita", "tar -xpf a.tar"]


class Masking(unittest.TestCase):
    def test_every_way_to_type_a_password(self):
        for line in TYPED:
            with self.subTest(line):
                out = trail.mask(line.format(s=SECRET))
                self.assertNotIn(SECRET, out)
                self.assertEqual(out.split()[0], line.split()[0] if "{s}" not in line.split()[0] else out.split()[0])

    def test_what_has_no_password_stays_as_it_is(self):
        for line in HARMLESS:
            self.assertEqual(trail.mask(line), line)

    def test_a_password_from_a_form_is_out_wherever_it_stands(self):
        a = make()
        a.keep_out(SECRET)
        a.trail.add("x", f"true {SECRET}xyz")
        self.assertNotIn(SECRET, "".join(a.trail.lines() + a.trail.above()))


class Lines(unittest.TestCase):
    def setUp(self):
        self.a = make()
        self.t = self.a.trail

    def test_a_job_that_only_looks_is_there_once(self):
        with mock.patch.dict(ACTIONS, {"sys.uptime": lambda ui, target=None: [ui.trail.shown() for _ in range(5)]}):
            for _ in range(3):
                self.a.run_action("sys.uptime")
        self.assertEqual(self.t.lines(), ["uptime"])
        self.assertIn("       $ uptime", self.t.above())

    def test_a_job_that_was_left_is_not_there(self):
        def left(ui, target=None):
            raise Stop
        with mock.patch.dict(ACTIONS, {"sys.uptime": left}):
            self.a.run_action("sys.uptime")
        self.assertEqual(self.t.lines(), [])

    def test_a_change_is_there_with_what_history_says(self):
        def change(ui, target=None):
            ui.trail.ran(["true", "x"], look=True)
            ui.trail.ran(["true", "y"])
            self.t.heard({"what": "Did it", "command": "true one; true two", "root": False})
        with mock.patch.dict(ACTIONS, {"services.restart": change}):
            self.a.run_action("services.restart")
        self.assertEqual(self.t.lines(), ["true one; true two"])

    def test_a_job_that_failed_is_there_with_what_it_tried(self):
        with mock.patch.dict(ACTIONS, {"services.start": lambda ui, target=None: ui.trail.ran(["true", "broken"])}):
            self.a.run_action("services.start")
        self.assertEqual(self.t.lines(), ["true broken"])

    def test_a_question_to_a_database_is_there_as_it_was_asked(self):
        def look(ui, target=None):
            ui.trail.ran(["systemctl", "is-active", "mariadb"], True, True)
            ui.trail.ran(["mariadb", "-N", "-B"], True, True, "select version()")
            ui.trail.ran(["mariadb", "-N", "-B", "shop"], True, True, "select *\n  from stock")
            ui.trail.ran(["env", "-C", "/", "runuser", "-u", "postgres", "--", "psql", "-X", "-d", "postgres"], True, True, "select 'a' from pg_roles")
            ui.trail.shown()
        with mock.patch.dict(ACTIONS, {"db.busy": look}), mock.patch.object(trail, "program", return_value=True), mock.patch.object(self.a, "can_admin", return_value=True), mock.patch.object(trail.os, "geteuid", return_value=1000):
            self.a.run_action("db.busy")
        self.assertEqual(self.t.lines(), ["sudo mariadb shop -e 'select * from stock'", """sudo -u postgres psql -c 'select '"'"'a'"'"' from pg_roles'"""])

    def test_what_was_typed_for_a_job_is_in_its_line(self):
        def look(ui, target=None):
            ui.answered("shop.example.com")
            ui.trail.shown()
        with mock.patch.dict(ACTIONS, {"sites.test": look}), mock.patch.object(trail, "program", return_value=True):
            self.a.run_action("sites.test")
        self.assertEqual(self.t.lines(), ["curl -I shop.example.com"])

    def test_quoted_brackets_and_sudo_itself_are_fine(self):
        with mock.patch.object(trail, "program", lambda name: name in ("find", "sudo", "true")):
            for line, want in (("find / '(' -path /proc -o -path /sys ')' -prune", True), ("sudo -l -U jo", True), ("true; nosuch", False), ("true 'a", False), ("sudo nosuch", False)):
                self.assertEqual(trail.runs(line), want, line)

    def test_something_opened_in_a_list_is_there_too(self):
        def look(ui, target=None):
            ui.on_screen(page=False)
            for _ in range(90):
                ui.trail.ran(["cat", "/proc/stat"], look=True)           # it refreshes
            ui.on_screen(page=False)
            ui.trail.ran(["ps", "-o", "comm=", "-p", "1"], look=True)
            ui.trail.ran(["ps", "-o", "ppid=,user=", "-p", "1"], look=True)
            ui.on_screen(title="The program systemd")
        with mock.patch.dict(ACTIONS, {"proc.top": look}), mock.patch.object(trail, "program", return_value=True):
            self.a.run_action("proc.top")
        self.assertEqual([(r["what"], r["line"]) for r in self.t.rows], [("Live view", "top"), ("The program systemd", "ps -fp 1")])

    def test_a_job_inside_another_one(self):
        from jpp import upkeep
        pid = str(os.getpid())

        def look(ui, target=None):
            ui.on_screen(page=False)
            upkeep.details(ui, pid, "python3")
            ui.inner("proc.files", pid)
            ui.trail.ran(["ls", "-l", f"/proc/{pid}/fd"], look=True)
            ui.on_screen(title="Files it has open")
        with mock.patch.dict(ACTIONS, {"proc.top": look}), mock.patch.object(trail, "program", return_value=True), mock.patch.object(self.a, "can_admin", return_value=False), mock.patch.object(self.a, "getkey", side_effect=["esc"] * 9):
            self.a.run_action("proc.top")
        self.assertEqual(self.t.lines(), ["top", f"ps -fp {pid}", f"ls -l /proc/{pid}/fd"])

    def test_what_j_plus_plus_looks_at_after_a_change_is_no_action(self):
        def change(ui, target=None):
            self.t.heard({"what": "Restarted it", "command": "true restart", "root": False})
            ui.trail.ran(["true", "status"], look=True)
            ui.on_screen(title="Status")
        with mock.patch.dict(ACTIONS, {"services.restart": change}):
            self.a.run_action("services.restart")
        self.assertEqual(self.t.lines(), ["true restart"])

    def test_sql_stays_out_and_undo_is_marked(self):
        self.t.heard({"what": "SQL in shop: delete from x", "command": "mariadb: delete from x", "root": True})
        self.assertEqual(self.t.lines(), [])
        self.t.heard({"what": "Made it", "command": "true a", "root": False})
        self.t.heard({"what": "Undid: Made it", "command": "true b", "root": False})
        self.assertEqual(self.t.lines(), ["true a", "true b"])
        self.assertRegex("\n".join(self.t.above()), r"Made it  \(undone\)")

    def test_what_isnt_a_real_command_is_only_a_note(self):
        with mock.patch.object(trail.shutil, "which", lambda name, path=None: "/usr/bin/" + name if name in ("nano", "systemctl") else None):
            for line, want in (("write /etc/x.conf", "nano /etc/x.conf"), ("sudo write '/etc/a b'; sudo systemctl reload nginx", "nano '/etc/a b'; systemctl reload nginx"), ("edit /etc/x; restart nginx", "nano /etc/x; systemctl restart nginx"),
                               ("nosuchprogram a", "# nosuchprogram a"), ("echo 'open", "# echo 'open"), ("echo a\necho b", "# echo a \u23ce echo b")):
                with mock.patch.object(self.a, "can_admin", return_value=False):
                    self.t.add("x", line)
                self.assertEqual(self.t.rows[-1]["line"], want)
        self.t.add("Linux command", f"PGPASSWORD={SECRET} true", typed=True)        # brought back and run, it would use a wrong password
        self.assertTrue(self.t.rows[-1]["line"].startswith("# "))

    def test_names_are_safe(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("it's", "$(touch pwned)", "two\nlines", "\x1b[31mred", "; touch pwned", "-rf", "a\\b"):
                os.makedirs(os.path.join(d, name), exist_ok=True)
                self.t.add("Opened", f"cd {trail.quote(os.path.join(d, name))}")
                line = self.t.rows[-1]["line"]
                self.assertNotRegex(line, r"[\x00-\x1f]")
                self.assertEqual(subprocess.run(["bash", "-c", line + " && pwd -P"], capture_output=True, text=True, cwd=d).stdout, os.path.realpath(os.path.join(d, name)) + "\n")
            self.assertFalse([f for f in os.listdir(d) if f == "pwned"])

    def test_only_what_the_person_did(self):
        import threading
        t = threading.Thread(target=lambda: self.t.add("x", "true background"))
        t.start()
        t.join()
        self.t.ran(["true", "x"])                               # no job goes on: j++ looks by itself
        self.assertEqual(self.t.lines(), [])

    def test_long_lists(self):
        for n in range(700):
            self.t.add("x", f"true {n}")
        self.assertEqual((len(self.t.rows), len(self.t.lines()), self.t.lines()[-1]), (trail.MOST, 200, "true 699"))
        self.assertEqual(len(self.t.above()), 2 + 20 + 1)
        self.assertIn("the last 10 of 500", self.t.above()[0])


class Table(unittest.TestCase):
    def test_every_line_is_for_a_real_job_and_bash_can_read_it(self):
        self.assertEqual([j for j in trail.SHOWS if j not in spec.JOBS], [])
        lines = [line.replace("{web_test}", "nginx -t").replace("{web}", "nginx").replace("{dbs}", "true").replace("{}", "x").replace("{2}", "y") for line in trail.SHOWS.values()]
        self.assertEqual(subprocess.run(["bash", "-n"], input="\n".join(lines), capture_output=True, text=True).stderr, "")
        for line in lines:
            shlex.split(line)
            if line == trail.SHOWS["disk.speed"]:               # it writes a file to measure, and takes it away
                continue
            self.assertNotRegex(line, r"\b(?:rm|mv|dd|mkfs|systemctl (?:stop|restart|start)|apt(?:-get)? (?:install|remove|upgrade))\b")      # they only look

    def test_history_tells_the_log(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(history, "DIR", d), mock.patch.object(history, "FILE", d + "/h"), mock.patch.object(history, "audit"):
            a = make()
            history.add("Did it", "true x")
            self.assertEqual(a.trail.lines(), ["true x"])


class OwnScreen(unittest.TestCase):
    def test_what_is_to_be_read_stays(self):
        for line, own in (("bash", True), ("sudo bash", True), ("bash -l", True), ("python3", True), ("python3 -i", True), ("less x", True), ("sudo nano x", True), ("top", True), ("sh hello.sh", False), ("sudo bash x.sh", False),
                          ("python3 -m json.tool a", False), ("sh -c 'echo a'", False), ("./hello.sh", False), ("ls", False), ("", False), ("sudo", False)):
            self.assertEqual(own_screen(shlex.split(line)), own, line)


if __name__ == "__main__":
    unittest.main()
