import shutil
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import actions, doctor, match, spec

COMMANDS = {"make", "reset", "zip", "find", "install", "who", "nginx", "ssh", "ls", "cat", "kill", "top", "free", "echo",
            "grep", "ping", "host", "mount", "docker", "reboot", "passwd", "test", "file", "split"}


def which(name, path=None, **k):
    return f"/usr/bin/{name}" if name in COMMANDS else None


def first(line):
    """What j++ does with a line, like app.handle_text decides it."""
    if match.is_trouble(line):
        return "trouble", None
    if match.is_linux(line):
        return "linux", None
    if match.has_negation(line):
        return "not", None
    results, _ = match.match(line)
    return (results[0][1], match.extract_target(line, results[0][1])) if results else (None, None)


@mock.patch.object(shutil, "which", which)
class Lines(unittest.TestCase):
    def test_every_example_leads_somewhere_in_its_own_area(self):
        for a in spec.AREAS:
            for s in a["subs"]:
                action, _ = first(s["example"])
                self.assertNotIn(action, ("linux", "trouble", "not", None), s["example"])
                if not s["options"]:
                    self.assertEqual(action, f"go:{a['name']}/{s['name']}", s["example"])

    def test_english_that_starts_with_a_command(self):
        for line in ["make anita an admin", "reset anita's password", "zip the logs folder", "find the file called x",
                     "install htop", "who is logged in", "file a report please"]:
            self.assertNotEqual(first(line)[0], "linux", line)

    def test_linux_stays_linux(self):
        for line in ["ls -la", "make install", "make clean", "zip a.zip b", "kill 1234", "find . -name x", "who am i",
                     "cat /etc/hosts", "test -f x", "echo it is not working", "grep 'not working' log", "mount /dev/sdb1 /mnt",
                     "cd /tmp", "X=1 ls", "./run.sh", "ls | wc -l", "docker ps", "reboot", "time ls", "split file"]:
            self.assertEqual(first(line)[0], "linux", line)

    def test_names(self):
        for line, action, name in [
                ("add a user called anita", "stub:Users/People/Add a person", "anita"),
                ("add a user called Anita", "stub:Users/People/Add a person", "Anita"),
                ("restart nginx", "web.restart", None), ("restart ssh", "services.restart", "ssh"),
                ("restrat ssh", "services.restart", "ssh"), ("stop nginx", "services.stop", "nginx"),
                ("install htop", "updates.add", "htop"), ("what is using port 80", "net.port", "80"),
                ("ping google.com", "net.ping", "google.com"), ("open the folder /var/log", "files.open", "/var/log"),
                ("what is filling /var", "disks.biggest", "/var"), ("restart backup", "services.restart", "backup"),
                ("create a database called shop", "stub:Databases/Databases/Create a database", "shop"),
                ("does shop.example.com point here", "domains.check", "shop.example.com")]:
            self.assertEqual(first(line), (action, name), line)

    def test_trouble(self):
        for line in ["nginx won't start", "ssh is not working", "nginx won\u2019t start", "my site is down", "no internet",
                     "the disk is full", "docker is broken", "what's wrong", "what is wrong with nginx", "why is it slow",
                     "bash: /srv/x: Permission denied", "nginx: [emerg] bind() to 0.0.0.0:80 failed",
                     "E: Could not get lock /var/lib/dpkg/lock-frontend", "my database keeps crashing"]:
            self.assertEqual(first(line)[0], "trouble", line)

    def test_not_runs_nothing(self):
        for line in ["don't stop nginx", "do not restart ssh", "never update"]:
            self.assertEqual(first(line)[0], "not", line)


class Menus(unittest.TestCase):
    def test_shape(self):
        self.assertEqual(len(spec.AREAS), 8)
        for a in spec.AREAS:
            self.assertLessEqual(len(a["subs"]), 8)
            for s in a["subs"]:
                self.assertLessEqual(len(s["options"]), 8, s["name"])
                for o in s["options"] + s["more"] + a["more"]:
                    self.assertTrue(o["action"] is None or o["action"] in actions.ACTIONS, o)
        for action in spec.PHRASES:
            self.assertIn(action, actions.ACTIONS)

    def test_known_problems(self):
        self.assertGreaterEqual(len(doctor.PROBLEMS), 20)


if __name__ == "__main__":
    unittest.main()
