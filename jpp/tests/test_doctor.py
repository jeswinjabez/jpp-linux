import unittest
from unittest import mock

import helpers
from jpp import doctor


class Look(doctor.Look):
    """A machine where every command answers nothing."""

    def __init__(self, service=None, answers=None):
        self.service, self.root = service, False
        self.unit = {"User": "jpp-nobody", "WorkingDirectory": "/srv/jpp-nowhere"} if service == "app" else {}
        self.answers = answers or {}

    def run(self, *cmd, root=False, timeout=20):
        for start, out in self.answers.items():
            if " ".join(cmd).startswith(start):
                return 0, out
        return 1, ""


def keys(text, service=None):
    look = Look(service, {"ip route": "default via 10.0.0.1 dev eth0"})      # connected, so names are what's left
    with mock.patch.object(doctor, "_reaches", lambda *a, **k: True):
        return [f.key for f in doctor.from_text(look, text.splitlines())]


class Messages(unittest.TestCase):
    def test_messages_people_paste(self):
        for text, key, service in [
                ("write /var/log/x: No space left on device", "disk_full", None),
                ("bind() to 0.0.0.0:80 failed (98: Address already in use)", "port", "nginx"),
                ("Error: listen EADDRINUSE: address already in use :::3000", "port", None),
                ("touch: cannot touch '/srv/x': Read-only file system", "readonly", None),
                ("Out of memory: Killed process 812 (node) total-vm:912kB", "oom", None),
                ("bash: /srv/jpp-nowhere/x: Permission denied", "permission", None),
                ("curl: (6) Could not resolve host: deb.debian.org", "dns", None),
                ("Temporary failure in name resolution", "dns", None),
                ("socket() [::]:80 failed (97: Address family not supported by protocol)", "ipv6", "nginx"),
                ("app.service: Failed to determine user credentials: No such process", "user", "app"),
                ("app.service: Changing to the requested working directory failed: No such file or directory", "workdir", "app"),
                ("accept4() failed (24: Too many open files)", "open_files", "nginx"),
                ("E: dpkg was interrupted, you must manually run 'sudo dpkg --configure -a'", "apt_interrupted", None)]:
            self.assertIn(key, keys(text, service), text)

    def test_ordinary_lines_find_nothing(self):
        for text in ["Started nginx.service - A high performance web server.", "Accepted publickey for jo from 10.0.0.2 port 22",
                     "", "GET /index.html 200", "error"]:
            self.assertEqual(keys(text), [], text)

    def test_time_is_not_a_port(self):
        f = doctor.from_text(Look("nginx"), ["Dec 27 08:49:12 u1 nginx[1]: bind() to 0.0.0.0:80 failed "
                                             "(98: Address already in use)"])[0]
        self.assertIn("80", f.cause)
        self.assertNotIn("49", f.cause)

    def test_one_finding_per_kind_of_problem(self):
        self.assertEqual(keys("a: No space left on device\nb: No space left on device"), ["disk_full"])

    def test_which_service(self):
        here = {"nginx", "ssh", "redis-server"}
        with mock.patch.object(doctor.system, "unit_exists", lambda n: n in here), \
                mock.patch.object(doctor.system, "web_server", lambda: "nginx"), \
                mock.patch.object(doctor.system, "ssh_service", lambda: "ssh"):
            for line, name in [
                    ("nginx won't start", "nginx"), ("what's wrong with nginx", "nginx"), ("what is wrong with nginx", "nginx"),
                    ("why won\u2019t nginx start", "nginx"), ("my website is down", "nginx"), ("redis is not working", "redis-server"),
                    ("grafana won't start", "grafana"), ("what is wrong with grafana", "grafana"),
                    ("what's wrong", None), ("what is wrong", None), ("what is wrong?", None), ("whats wrong", None),
                    ("what went wrong", None), ("something is wrong", None), ("something is broken", None),
                    ("everything is slow", None), ("the server is slow", None), ("why is it slow", None),
                    ("it is not working", None), ("nothing is working", None), ("no internet", None), ("the disk is full", None),
                    ("help it is broken", None), ("the internet is not working", None)]:
                self.assertEqual(doctor.name_in(line), name, line)

    def test_redis_8_and_a_wrong_word(self):
        said = "12:M # Unresolved Configuration(s) Detected:\n12:M # >>> 'foo 1'\n12:M # Module Configuration detected without loadmodule directive: aborting"
        look = doctor.Look("redis-server")
        with mock.patch.object(look, "read", return_value="port 6379\nfoo  1\n"), mock.patch("jpp.configs.files_of", return_value=["/etc/redis/redis.conf"]):
            f = doctor.bad_config(look, said)
        self.assertIn("/etc/redis/redis.conf on line 2: the option \"foo\" doesn't exist", f.cause)

    def test_without_admin_rights_it_says_so(self):
        for root, word in ((True, "found nothing I know"), (False, "Without admin rights")):
            ui = helpers.QuietApp()
            doctor.nothing_found(ui, None, "the server", "", root)
            self.assertIn(word, ui.stack[-1].status[0][0])

    def test_looking_never_changes_anything(self):
        with self.assertRaises(ValueError):
            doctor.Look().run("touch", "/tmp/x")


if __name__ == "__main__":
    unittest.main()
