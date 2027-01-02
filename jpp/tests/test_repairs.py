"""The mistakes that the full check of 1.0.0 found, so they stay away."""
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401
from helpers import QuietApp as app
from jpp import doctor, form, history, match, notepad, servers, steps, system, ui, watch


class Words(unittest.TestCase):
    def best(self, text):
        found = match.match(text)[0]
        return found[0][2] if found else None

    def test_polite_words_change_nothing(self):
        for name in ("Pods of an app", "Status page", "Change a password"):
            self.assertEqual(self.best(f"please {name.lower()}"), self.best(name))
            self.assertEqual(self.best(f"can you {name.lower()}?"), self.best(name))

    def test_a_typing_mistake_in_the_name_of_a_job(self):
        for typed, meant in (("Pots of an app", "Ports of an app"), ("chnage my own password", "Change my own password")):
            self.assertIn(meant, [r[2] for r in match.match(typed)[0][:4]])


class Answers(unittest.TestCase):
    def test_addresses(self):
        for good in ("10.0.0.5", "web1", "web1.example.com", "fd00::5", "3com.example"):
            self.assertIsNone(steps.is_host(good), good)
        for bad in ("300.1.1.1", "10.0.0.1.5", "10.0.0", "a b", "-x", "fd00:::5", "x;y"):
            self.assertTrue(steps.is_host(bad), bad)
        for bad in ("300.1.1.1", "1.2", "a b"):
            self.assertTrue(steps.is_domain(bad), bad)
        for good in ("web1:3000", "10.0.0.5", "[fd00::5]:3000"):
            self.assertIsNone(steps.is_place(good), good)
        for bad in ("web1:0", "web1:70000", "web1:", "300.1.1.1:80", "web1:x"):
            self.assertTrue(steps.is_place(bad), bad)

    def test_one_line_only(self):
        field = form.Field(("Name", 0), "text", "Which name?")
        fits = form.Form.fits if hasattr(form, "Form") else None
        self.assertEqual(fits(None, field, "a\nb")[1], "That has to be one line.")
        self.assertEqual(fits(None, field, "a b")[1] or "", "")

    def test_a_file_that_is_there_may_be_called_anything(self):
        fits = form.Form.fits
        field = form.Field(("What", 0), "path", "Which file?")
        with tempfile.TemporaryDirectory() as d:
            for name in ("two\nlines", "ends with a space ", "tab\there"):
                open(f"{d}/{name}", "w").close()
                self.assertEqual(fits(None, field, f"{d}/{name}")[:2], (f"{d}/{name}", ""))
                self.assertIsNone(steps.there(f"{d}/{name}"))
            self.assertEqual(fits(None, field, f"{d}/no\nfile")[1], "That has to be one line.")


class Undoing(unittest.TestCase):
    def test_a_new_file_takes_its_new_folders_with_it(self):
        with tempfile.TemporaryDirectory() as d:
            a = app()
            code, out, back = doctor.write_file(a, f"{d}/one/two/x.conf", "hello\n")
            self.assertEqual((code, len(back)), (0, 2))
            open(f"{d}/one/mine", "w").close()
            for c in back:
                self.assertEqual(system.run(["sh", "-c", c])[0], 0)
            self.assertEqual(os.listdir(f"{d}/one"), ["mine"])          # what somebody else put there stays

    def test_a_rule_less_is_fine_when_the_firewall_is_off(self):
        from jpp import actions
        a = app()
        asked = []
        with mock.patch.object(a, "blocked", side_effect=lambda c: asked.append(c[-1]) or "delete" in c[-1]), mock.patch.object(a, "confirm", return_value=False):
            actions.undo_entry(a, 0, {"what": "Set up the firewall", "undo": ["ufw --force disable", "ufw delete allow 22/tcp"], "time": "", "command": "x"})
        self.assertEqual(asked, ["ufw --force disable"])


class Files(unittest.TestCase):
    def test_damaged_files_dont_stop_anything(self):
        with tempfile.TemporaryDirectory() as d:
            for text in (b"\xff\xfe\x00", b"5\n[1]\n{\"what\": 3}\n", b"{"):
                with open(f"{d}/f", "wb") as f:
                    f.write(text)
                with mock.patch.object(history, "FILE", f"{d}/f"):
                    self.assertEqual(history.load(), [])
                with mock.patch.object(servers, "FILE", f"{d}/f"):
                    self.assertEqual(servers.load(), [])

    def test_a_full_disk(self):
        a = app()
        with mock.patch.object(watch, "keep_seen", side_effect=OSError(28, "No space left on device")):
            self.assertFalse(watch.kept(a, {}))
        self.assertIn("full", a.msg)


class Screen(unittest.TestCase):
    def test_wide_signs(self):
        self.assertEqual([ui.cells(x) for x in ("abc", "\u65e5\u672c", "a\U0001f389", "\u28ff")], [3, 4, 3, 1])
        row = [("\u65e5\u672c" + " " * 8, 0), ("|", 0)]
        self.assertEqual(ui.cells("".join(t for t, _ in ui.in_cells(row))), 11)

    def test_old_terminals_have_no_pointer_to_hide(self):
        import curses
        with mock.patch("curses.curs_set", side_effect=curses.error("not supported")):
            ui.pointer(0)
            notepad.pointer(1)

    def test_one_byte(self):
        self.assertEqual(system.gigabytes(1), "1 byte")


class SecondRound(unittest.TestCase):
    """What the check of 1.0.1 itself found."""

    def test_a_refused_restart_is_done_for_real(self):
        ran = []

        def run(cmd, **more):
            ran.append(cmd)
            return (1, "start request repeated too quickly") if len(ran) == 1 else (0, "")
        a = app()
        with mock.patch.object(system, "run", run), mock.patch.object(system, "started_too_often", lambda line: ["mariadb"]), \
                mock.patch.object(system, "uses_apt", lambda c: False), mock.patch.object(a, "allowed", lambda c: (True, "")):
            self.assertEqual(a.capture(["sh", "-c", "systemctl try-reload-or-restart mariadb"])[0], 0)
            self.assertEqual(ran[-1], ["sh", "-c", "systemctl restart mariadb"])
            ran.clear()
            a.capture(["systemctl", "try-restart", "mariadb"])
            self.assertEqual(ran[-1], ["systemctl", "restart", "mariadb"])

    def test_a_job_called_never_is_found_with_a_typing_mistake(self):
        self.assertTrue(match.misspelt("Never load a moule"))
        self.assertFalse(match.misspelt("do not restart nginx"))

    def test_numbers_are_no_server_names(self):
        for bad in ("0", "99999"):
            self.assertTrue(steps.is_host(bad), bad)
        for good in ("web1", "1a", "3com.example"):
            self.assertIsNone(steps.is_host(good), good)

    def test_a_certificate_counts_however_its_line_is_written(self):
        from jpp import pulse
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(f"{d}/nginx/sites-enabled")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "6", "-subj", "/CN=x.test", "-keyout", f"{d}/x.key", "-out", f"{d}/x.crt"], capture_output=True, check=True)
            for text, there in ((f"server {{ listen 443 ssl; ssl_certificate {d}/x.crt; ssl_certificate_key {d}/x.key; }}", True),
                                (f"server {{\n    ssl_certificate   \"{d}/x.crt\";\n}}", True), (f"server {{\n  # ssl_certificate {d}/x.crt;\n}}", False)):
                with open(f"{d}/nginx/sites-enabled/x", "w") as f:
                    f.write(text)
                out = system.run(["sh", "-c", "turn=0\n" + pulse.SLOW.replace("/etc/nginx", f"{d}/nginx").replace("/etc/apache2", d)], timeout=60)[1]
                self.assertEqual(len(re.findall(r"(?m)^cert [56]$", out)), int(there), text)

    def test_a_waiting_copy_is_not_called_broken(self):
        from jpp import balance
        said = ("# pxname,svname,scur,stot,status,lastchg,check_status\ndb-main,a,1,9,UP,60,L7OK\ndb-main,b,0,0,DOWN,60,L7STS\ndb-main,c,0,0,DOWN,60,L4CON\n"
                "shop,a,0,0,DOWN,60,* L7STS\n")
        main, shop = balance.Group("db-main", 5000, "tcp", "roundrobin", "patroni /primary"), balance.Group("shop", 80, "http")
        main.servers, shop.servers = [[n, f"10.0.0.{k}:5432", True] for k, n in enumerate("abc", 1)], [["a", "10.0.0.1:80", True]]
        pages = []
        a = app()
        a.page = lambda title, text, **more: pages.append(text if isinstance(text, str) else str(text))
        with mock.patch.object(balance, "look", lambda *args, **more: (True, said)), mock.patch.object(balance, "there", lambda ui: [main, shop]), mock.patch.object(system, "is_active", lambda n: "active"):
            balance.status(a)
        self.assertRegex(pages[0], r"a +10.0.0.1:5432 +works")
        self.assertRegex(pages[0], r"b +10.0.0.2:5432 +waits \(it isn't the main one\)")
        self.assertRegex(pages[0], r"c +10.0.0.3:5432 +DOESN'T ANSWER")
        self.assertRegex(pages[0], r"a +10.0.0.1:80 +DOESN'T ANSWER")

    def test_every_check_of_settings_counts_as_looking(self):
        """"Recent errors" runs it to find the cause, and may only look."""
        from jpp import configs, guard
        for name, (_, cmd) in configs.KNOWN.items():
            self.assertTrue(cmd is None or guard.read_only(cmd), name)
        self.assertFalse(guard.read_only(["haproxy", "-D", "-f", "/etc/haproxy/haproxy.cfg"]))

    def test_the_hint_of_the_journal_is_said_in_plain_words(self):
        from jpp import app as screen
        hint = "Hint: You are currently not seeing messages from other users and the system.\n      Users in groups 'adm', 'systemd-journal' can see all messages.\n      Pass -q to turn off this notice.\n"
        self.assertEqual(screen.JOURNAL_HINT.sub("", hint + "Jan 02 07:00:00 web x[1]: hello\n"), "Jan 02 07:00:00 web x[1]: hello\n")
        self.assertEqual(screen.JOURNAL_HINT.sub("", hint), "")

    def test_nothing_found_is_not_said_when_j_could_not_look(self):
        from jpp import app as screen
        a = app()
        a.refused = screen.ONLY_ADMINS
        a.say("No failed logins in the last 30 days.")
        self.assertEqual((a.said[-1], a.msg_bad), (screen.ONLY_ADMINS, True))
        a.refused = None
        a.say("No failed logins in the last 30 days.")
        self.assertEqual(a.said[-1], "No failed logins in the last 30 days.")
        with mock.patch.object(os, "geteuid", lambda: 1000), mock.patch.object(a, "can_admin", lambda: False):
            a.nothing("No address is blocked right now.")
        self.assertEqual((a.said[-1], a.msg_bad), (screen.ONLY_ADMINS, True))

    def test_visits_go_on_when_a_server_fails(self):
        from jpp import balance
        for g in (balance.Group("db-main", 5000, "tcp", "roundrobin", "patroni /primary"), balance.Group("shop", 80, "http"), balance.Group("sql", 3307, "tcp", "leastconn", "mysql-check user jpp_check")):
            g.servers = [["a", "10.0.0.1:80", True]]
            self.assertIn("    option redispatch 1\n", g.text())
            with mock.patch.object(balance, "read", lambda ui, path: g.text()):
                self.assertEqual(balance.groups(None)[0].text(), g.text())

    def test_other_servers_wait_for_their_own_updates(self):
        from jpp import dbcopy
        line = dbcopy.installing("postgresql etcd-server")
        self.assertIn("DPkg::Lock::Timeout", line)
        self.assertEqual(system.run(["sh", "-nc", line])[0], 0)


if __name__ == "__main__":
    unittest.main()
