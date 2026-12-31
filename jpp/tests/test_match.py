import shutil
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import actions, doctor, match, spec

COMMANDS = {"make", "reset", "zip", "find", "install", "who", "nginx", "ssh", "ls", "cat", "kill", "top", "free", "echo",
            "grep", "ping", "host", "mount", "docker", "reboot", "passwd", "test", "file", "split"}


QUESTIONS = """show my sites | why is my site down | when does my certificate expire | show my databases |
which database is the biggest | who is connected to the database | find a file | why is the disk full |
who can open this folder | who is logged in | who are the admins | who never logged in | which apps are running |
which app uses the most memory | why did an app stop | what is using port 80 | what is my ip |
why is the internet not working | who logged in | who tried to break in | which ports are open in the firewall |
what is using the most memory | show errors from today | add a site called shop | restart the web server |
check the web server settings | renew certificates | does shop.example.com point here | show domains |
show recent visits | which pages are visited most | create a database called shop | who can use the databases |
give anita access to the shop database | back up the shop database now | show database backups |
what is the database doing | show slow queries | open the folder /var/log | who can open /srv |
let anita edit /srv/shop | show the trash | restore report.pdf | share the folder /srv/reports |
who is using the shares | zip the logs folder | extract a file | add a user called anita | add anita to developers |
who is in the group sudo | make anita an admin | reset anita's password | who has no password | add a key for anita |
show login keys | is this server joined to the domain | join the company domain | who has which role |
give a role to a group | restart the shop app | show logs for the shop app | show app errors |
download the nginx image | clean up old images | show app groups | update an app group | show app data |
back up app data | what is my public ip | what is the server name | rename the server to shop-01 | look up debian.org |
which dns servers are used | show open ports | ping debian.org | how fast is the internet | check all servers |
run uptime on all servers | show the firewall | open port 443 | is ssh safe | turn off password login |
who logged in yesterday | who is blocked | protect against break-ins | install security updates |
are there security updates | who changed what | undo the last change | is my server safe | check security |
restart nginx | which services have failed | what is using the most cpu | how much disk space is free |
are there updates | install htop | show jobs | which jobs failed | show my backups | when was the last backup |
search the logs | show alerts | how was the server last night"""


def which(name, path=None, **k):
    return f"/usr/bin/{name}" if name in COMMANDS else None


def first(line):
    """What j++ does with a line, like app.handle_text decides it."""
    kind = match.route(line)
    if kind != "job":
        return kind, None
    results, _ = match.match(line)
    return (results[0][1], match.extract_target(line, results[0][1])) if results else (None, None)


@mock.patch.object(shutil, "which", which)
class Lines(unittest.TestCase):
    def test_short_questions(self):
        for line in QUESTIONS.replace("\n", " ").split(" | "):
            does = first(line.strip())[0]
            self.assertTrue(does == "trouble" or does in actions.ACTIONS or str(does).startswith("go:"), f"{line}: {does}")

    def test_english_that_starts_with_a_command(self):
        for line in ["make anita an admin", "reset anita's password", "zip the logs folder", "find the file called x",
                     "install htop", "who is logged in", "file a report please"]:
            self.assertNotEqual(first(line)[0], "linux", line)

    def test_linux_stays_linux(self):
        for line in ["ls -la", "make install", "make clean", "zip a.zip b", "kill 1234", "find . -name x",
                     "cat /etc/hosts", "test -f x", "echo it is not working", "grep 'not working' log", "mount /dev/sdb1 /mnt",
                     "cd /tmp", "X=1 ls", "./run.sh", "ls | wc -l", "docker ps", "reboot", "time ls", "split file"]:
            self.assertEqual(first(line)[0], "linux", line)

    def test_names(self):
        for line, action, name in [
                ("add a user called anita", "users.add", "anita"),
                ("add a user called Anita", "users.add", "Anita"),
                ("restart nginx", "web.restart", None), ("restart ssh", "ssh.restart", None),
                ("restrat cron", "services.restart", "cron"), ("stop nginx", "services.stop", "nginx"),
                ("install htop", "updates.add", "htop"), ("what is using port 80", "net.port", "80"),
                ("ping google.com", "net.ping", "google.com"), ("open the folder /var/log", "files.open", "/var/log"),
                ("what is filling /var", "disks.biggest", "/var"), ("restart backup", "services.restart", "backup"),
                ("create a database called shop", "db.create", "shop"),
                ("does shop.example.com point here", "domains.check", "shop.example.com")]:
            self.assertEqual(first(line), (action, name), line)

    def test_trouble(self):
        for line in ["nginx won't start", "ssh is not working", "nginx won\u2019t start", "my site is down", "no internet",
                     "the disk is full", "docker is broken", "what is wrong with nginx", "why is it slow",
                     "bash: /srv/x: Permission denied", "nginx: [emerg] bind() to 0.0.0.0:80 failed",
                     "E: Could not get lock /var/lib/dpkg/lock-frontend", "my database keeps crashing"]:
            self.assertEqual(first(line)[0], "trouble", line)

    def test_not_runs_nothing(self):
        for line in ["don't stop nginx", "do not restart ssh", "never update"]:
            self.assertEqual(first(line)[0], "not", line)


class Menus(unittest.TestCase):
    def test_shape(self):
        self.assertEqual([a["name"] for a in spec.BOXES], ["Keep it running", "People and access", "Apps and websites", "Files and storage", "Network", "Security", "Machines"])
        screens = [s["name"] for a in spec.AREAS for s in a["subs"]]
        self.assertEqual(len(screens), len(set(screens)))
        self.assertEqual(len(spec.JOBS), len({o["action"] for _, _, o in spec.every()}))
        for a in spec.AREAS:
            self.assertLessEqual(len(a["cards"]) + bool(a["more"]), 12)               # so many keys there are
            self.assertTrue(all(t in actions.ACTIONS for t in a["top"]), a["name"])
            for s in a["subs"]:
                self.assertLessEqual(len(s["options"]), 8 + (not s["more"]), s["name"])
                for o in s["options"] + s["more"] + a["more"]:
                    self.assertTrue(o["action"] is None or o["action"] in actions.ACTIONS, o)
        for action in spec.PHRASES:
            self.assertIn(action, actions.ACTIONS)

    def test_known_problems(self):
        self.assertGreaterEqual(len(doctor.PROBLEMS), 20)


if __name__ == "__main__":
    unittest.main()
