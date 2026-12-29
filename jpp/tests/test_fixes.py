"""Small faults that were found on a real Debian 13, so they stay away."""
import http.client
import os
import socket
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import databases, doctor, match, security, spec, steps, system, websites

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
            if " " not in o["label"]:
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


if __name__ == "__main__":
    unittest.main()
