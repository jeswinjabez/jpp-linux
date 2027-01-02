"""What j++ 1.0 added: what can be checked without a server."""
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from helpers import QuietApp
from jpp import actions, app, cicd, daytime, desktop, history, jobs, kubemore, limits, manual, mine, missing, monitor, own, steps, storage, system, upkeep, windomain
from jpp.steps import Put, Run

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.join(HERE, "..", "packaging")


class InAFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = folder.name
        for name, value in (("DIR", self.at), ("FILE", self.at + "/history.jsonl"), ("BACKUPS", self.at + "/backups")):
            p = mock.patch.object(history, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.file = self.at + "/some.conf"
        with open(self.file, "w") as f:
            f.write("a\n")

    def text(self):
        with open(self.file) as f:
            return f.read()


class TwoAdmins(InAFolder):
    def job(self, ui, meanwhile=None):
        """A job that adds a line to a file. meanwhile: what somebody else writes before the yes."""
        old = steps.read(ui, self.file)
        if meanwhile:
            with open(self.file, "w") as f:
                f.write(meanwhile)
        return steps.carry_out(ui, "Add b?", [Put(self.file, old + "b\n", root=False)], "b is there")

    def test_alone_it_works_and_undo_too(self):
        ui = QuietApp()
        self.assertTrue(self.job(ui))
        self.assertEqual(self.text(), "a\nb\n")
        actions.history_undo(ui)
        self.assertEqual(self.text(), "a\n")
        self.assertNotIn("changed again", str(ui.confirmed[-1]))

    def test_the_change_of_somebody_else_stays(self):
        ui = QuietApp()
        self.assertFalse(self.job(ui, "a\nc\n"))
        self.assertEqual(self.text(), "a\nc\n")
        self.assertIn("was changed meanwhile", ui.said[-1])
        self.assertTrue(self.job(ui))                           # the second time it starts from the new file
        self.assertEqual(self.text(), "a\nc\nb\n")

    def test_a_change_while_the_question_is_open(self):
        ui = QuietApp()
        real = ui.sure

        def slow(*a, **k):
            with open(self.file, "w") as f:
                f.write("z\n")
            return real(*a, **k)
        ui.sure = slow
        self.assertFalse(steps.carry_out(ui, "Write it?", [Put(self.file, "b\n", root=False)], "done"))
        self.assertEqual(self.text(), "z\n")

    def test_what_the_job_itself_changes_is_fine(self):
        ui = QuietApp()
        steps.read(ui, self.file)
        ui.capture(["sh", "-c", f"echo x > {self.file}"])
        self.assertTrue(steps.carry_out(ui, "Write it?", [Run(f"echo y > {self.file}", root=False), Put(self.file, "b\n", root=False)], "done"))
        self.assertEqual(self.text(), "b\n")

    def test_undo_says_when_the_file_was_changed_again(self):
        ui = QuietApp()
        self.job(ui)
        with open(self.file, "a") as f:
            f.write("by hand\n")
        ui.yes = False
        actions.history_undo(ui)
        self.assertIn("was changed again after that", str(ui.confirmed[-1]))
        self.assertIn("by hand", self.text())

    def test_the_last_change_has_no_undo(self):
        ui = QuietApp()
        self.job(ui)
        history.add("The failed mark of getty@tty1 is gone.", "systemctl reset-failed getty@tty1")
        actions.history_undo(ui)
        asked = str(ui.confirmed[-1])
        self.assertIn("The last thing you did has no Undo: The failed mark of getty@tty1 is gone. This is the one before it.", asked)
        self.assertNotIn("can't be undone", asked)
        self.assertEqual(self.text(), "a\n")

    def test_two_histories_at_once(self):
        script = f"import sys; sys.path.insert(0, {os.path.dirname(os.path.dirname(history.__file__))!r}); from jpp import history; history.DIR={self.at!r}; history.FILE={history.FILE!r}\nfor n in range(40): history.add(f'{{sys.argv[1]}} {{n}}', 'x', look=True); history.mark_undone(0)"
        both = [subprocess.Popen(["python3", "-B", "-c", script, who]) for who in "ab"]
        self.assertEqual([p.wait(60) for p in both], [0, 0])
        self.assertEqual(len(history.load()), 80)

    def test_settings_of_two_windows(self):
        file = self.at + "/settings.json"
        with mock.patch.object(mine, "PATH", file), mock.patch.object(mine, "SECOND", self.at + "/pins.json"), mock.patch.object(mine, "admins_favorites", return_value=None):
            app.save_settings({"mouse": True})
            here = app.load_settings()
            with open(file, "w") as f:                          # the other window
                json.dump({"mouse": True, "favorites": ["a"]}, f)
            here["always_ask"] = True
            app.save_settings(here)
            self.assertEqual(app.load_settings(), {"mouse": True, "favorites": ["a"], "always_ask": True})

    def test_looking_around_in_the_background_doesnt_count(self):
        system.SEEN.clear()
        t = threading.Thread(target=lambda: system.saw("/x", "1"))
        t.start()
        t.join()
        self.assertEqual(system.SEEN, {})


class Favorites(unittest.TestCase):
    """What somebody pinned stays: after an update, after a new installation, and when the file breaks."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = folder.name
        for name, value in (("HOME", self.at), ("PATH", self.at + "/.config/jpp/settings.json"), ("SECOND", self.at + "/.local/share/jpp/favorites.json"), ("admins_favorites", lambda: None)):
            p = mock.patch.object(mine, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_the_second_copy_steps_in(self):
        mine.load()
        mine.save({"favorites": ["Logs", "Databases"]})
        for what in ("", "{broken", None):
            if what is None:
                os.remove(mine.PATH)
            else:
                with open(mine.PATH, "w") as f:
                    f.write(what)
            self.assertEqual(mine.load()["favorites"], ["Logs", "Databases"])

    def test_an_emptied_box_stays_empty(self):
        mine.load()
        mine.save({"favorites": ["Logs"]})
        now = mine.load()
        now["favorites"] = []
        mine.save(now)
        self.assertEqual(mine.load()["favorites"], [])

    def test_nobody_gets_pins_that_arent_pins(self):
        os.makedirs(os.path.dirname(mine.SECOND))
        with open(mine.SECOND, "w") as f:
            f.write('{"a": 1}')
        self.assertNotIn("favorites", mine.load())
        with open(mine.SECOND, "w") as f:
            f.write('["Logs", 3, null]')
        self.assertEqual(mine.load()["favorites"], ["Logs"])


class Clock(unittest.TestCase):
    def setUp(self):
        self.addCleanup(daytime.set_again)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.zone = folder.name + "/localtime"
        for name, value in (("LOCAL", self.zone), ("_own", None), ("_seen", None), ("windows", None), ("behind", 0.0)):
            p = mock.patch.object(daytime, name, value)
            p.start()
            self.addCleanup(p.stop)

    def hour(self, name):
        if os.path.lexists(self.zone):
            os.remove(self.zone)
        os.symlink("/usr/share/zoneinfo/" + name, self.zone)
        with mock.patch.object(daytime.time, "time", return_value=1798790400.0):        # 2027-01-01, 08:00:00 in London
            return daytime.text()

    def test_old_names_of_windows(self):
        """Debian doesn't have Asia/Calcutta any more. Without a right name everything would be shown in London time."""
        with tempfile.TemporaryDirectory() as zones, mock.patch.object(daytime, "ZONES", zones):
            for name in ("Asia/Kolkata", "Europe/Berlin", "Asia/Tokyo"):
                os.makedirs(os.path.dirname(f"{zones}/{name}"), exist_ok=True)
                open(f"{zones}/{name}", "w").close()
            with open(zones + "/tzdata.zi", "w") as f:
                f.write("L Asia/Tokyo Japan\n")
            self.assertEqual([daytime.today(n) for n in ("Europe/Berlin", "Asia/Calcutta", "Japan", "Mars/Base", "")], ["Europe/Berlin", "Asia/Kolkata", "Asia/Tokyo", "", ""])
            sets = []
            with mock.patch.object(daytime, "_set", side_effect=sets.append):
                for name, windows in (("Europe/Berlin", None), ("Asia/Calcutta", None), ("UTC", None), ("UTC", 19800), ("Europe/Berlin", 19800), ("Europe/Berlin", 19800)):
                    if os.path.lexists(self.zone):
                        os.remove(self.zone)
                    os.symlink(f"{zones}/zoneinfo/../{name}" if name == "Europe/Berlin" else f"{zones}/zoneinfo/{name}", self.zone)
                    os.makedirs(zones + "/zoneinfo", exist_ok=True)
                    daytime.windows = windows
                    with mock.patch.object(daytime, "chosen", return_value=name):
                        daytime.follow()
                        daytime.follow()                    # nothing changed: nothing is set again
        self.assertEqual(sets[:4], ["", "Asia/Kolkata", "", "<+0530>-5:30"])
        self.assertEqual(set(sets[4:]), {""})               # what somebody chose here counts more than Windows

    def test_the_clock_of_windows(self):
        import datetime
        late = (datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))) + datetime.timedelta(hours=3)).isoformat(timespec="milliseconds")
        for says, behind in ((late, 10800), (datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"), 0), ("no such command", None)):
            with mock.patch.object(daytime.shutil, "which", return_value="powershell.exe"), mock.patch.object(daytime.os.path, "exists", return_value=False), \
                    mock.patch.object(daytime.subprocess, "run", return_value=mock.Mock(stdout=says + "\r\n")):
                found = daytime.ask_windows()
            if behind is None:
                self.assertIsNone(found)
            else:
                self.assertAlmostEqual(found[0], behind, delta=5)
                self.assertEqual(found[1], 19800 if behind else 0)


class Own(unittest.TestCase):
    def test_versions(self):
        self.assertGreater(own.number("1.0.0"), own.number("0.14.0"))
        self.assertGreater(own.number("0.14.0"), own.number("0.9.3"))

    def test_settings_of_somebody_else_are_checked(self):
        good = {"jpp": "1.0.0", "mine": {}, "servers": [{"name": "web1", "host": "10.0.0.5", "user": "root", "port": 22, "groups": []}]}
        self.assertTrue(own.right(good))
        for bad in ([], {"mine": {}}, {"jpp": "1", "servers": [{"name": "a", "host": "-oProxyCommand=x"}]}, {"jpp": "1", "servers": [{"name": "a b;c", "host": "x"}]}, {"jpp": "1", "servers": [{"name": "a", "host": "x", "user": "$(x)"}]},
                    {"jpp": "1", "servers": [{"name": "a", "host": "x", "port": "1;2"}]}, {"jpp": "1", "mine": []}):
            self.assertFalse(own.right(bad), bad)

    def test_lists_come_together(self):
        self.assertEqual(own.joined([{"name": "a", "host": "1"}], [{"name": "a", "host": "2"}, {"name": "b", "host": "3"}]), [{"name": "a", "host": "1"}, {"name": "b", "host": "3"}])
        self.assertEqual(own.joined_pins(["x"], ["y", "x"]), ["x", "y"])

    def test_the_newest_release(self):
        answer = {"tag_name": "v9.1.0", "body": "- **New:** much", "assets": [{"name": "notes.txt", "browser_download_url": "no"}, {"name": "jpp_9.1.0_all.deb", "browser_download_url": "https://x/jpp_9.1.0_all.deb", "digest": "sha256:" + "a" * 64}]}
        page = mock.MagicMock()
        page.__enter__.return_value.read.return_value = json.dumps(answer).encode()
        with mock.patch.object(own.urllib.request, "urlopen", return_value=page):
            self.assertEqual(own.newest(), {"version": "9.1.0", "url": "https://x/jpp_9.1.0_all.deb", "sha": "a" * 64, "news": "- **New:** much"})

    def test_the_manual(self):
        text = manual.roff()
        self.assertTrue(text.startswith('.TH "J++"'))
        self.assertIn("\\-\\-check", text)
        self.assertNotIn("\n'", text)
        self.assertIn("## Description", manual.text())

    def test_the_changelog_knows_this_version(self):
        with open(os.path.join(HERE, "..", "CHANGELOG.md") if os.path.exists(os.path.join(HERE, "..", "CHANGELOG.md")) else "/usr/lib/jpp/jpp/CHANGELOG.md") as f:
            self.assertIn(f"## {own.__version__}\n", f.read())


@unittest.skipUnless(os.path.isdir(PACKAGE), "only in the source")
class Package(unittest.TestCase):
    def test_the_scripts_are_right(self):
        for name in ("postinst", "prerm", "postrm"):
            self.assertEqual(subprocess.run(["sh", "-n", f"{PACKAGE}/DEBIAN/{name}"]).returncode, 0, name)

    def test_keys_are_never_deleted(self):
        with open(f"{PACKAGE}/DEBIAN/postrm") as f:
            text = f.read()
        gone = re.search(r"for file in (.*?);\s*do\s*rm", text.replace("\\\n", " "), re.S).group(1).split() + re.findall(r"/etc/jpp/(\w+)", text)
        for keep in ("keys", "encrypted-backups", "ca", "jobs.sh", "msmtprc", "mail-password", "dns", "shop", "registry", "rclone.conf"):
            self.assertNotIn(keep, gone)
        self.assertNotRegex(text, r"rm -rf /etc/jpp(\s|$)")


class Devops(unittest.TestCase):
    def test_hosts_of_a_playbook(self):
        self.assertEqual(cicd.hosts_in("- hosts: web,db\n  tasks: []\n- name: x\n  hosts: all   # everyone\n"), ["web", "db", "all"])
        here = {"name": "web1", "host": "10.0.0.5", "user": "anita", "port": 22, "groups": ["front end"]}
        out = cicd.inventory([here], ["web", "all"])["all"]
        self.assertTrue(out["hosts"]["web1"]["ansible_become"])
        self.assertEqual(sorted(out["children"]), ["front_end", "web"])

    def test_what_ansible_did(self):
        text = cicd.recap("PLAY RECAP ***\nweb1   : ok=3    changed=1    unreachable=0    failed=0    skipped=0\nweb2 : ok=0 changed=0 unreachable=1 failed=0\n")
        self.assertRegex(text, r"web1\s+worked\s+1 changed\s+3 steps done")
        self.assertRegex(text, r"web2\s+DOESN'T ANSWER")

    def test_what_terraform_would_do(self):
        plan = {"resource_changes": [{"address": "a.b", "change": {"actions": ["create"]}}, {"address": "a.c", "change": {"actions": ["delete", "create"]}}, {"address": "a.d", "change": {"actions": ["no-op"]}}]}
        self.assertEqual(cicd.planned(plan), [("DELETED, and made new", "a.c"), ("new", "a.b")])

    def test_settings_of_a_chart(self):
        self.assertEqual(kubemore.nested({"a.b": "1", "a.c": "true", "d": "007"}), {"a": {"b": 1, "c": True}, "d": "007"})
        self.assertIsNone(kubemore.fits("a.b=1 c='x y'"))
        self.assertIn("name=value", kubemore.fits("nothing"))
        self.assertIn("twice", kubemore.fits("a=1 a.b=2"))

    def test_rules_for_prometheus_are_yaml(self):
        text = monitor.rules_text([{"name": "disk", "expr": "x < 1", "for": "5m", "words": "the disk {{ $value }}"}])
        self.assertEqual(json.loads(text.split("\n", 1)[1])["groups"][0]["rules"][0]["alert"], "disk")


class Windows(unittest.TestCase):
    def test_passwords_that_windows_takes(self):
        self.assertIsNone(windomain.wrong_word("Correct-horse"))
        self.assertIsNone(windomain.wrong_word("abcDEF12"))
        for bad in ("Ab1-", "abcdefghij", "abcdefgh1"):
            self.assertTrue(windomain.wrong_word(bad), bad)

    def test_settings_in_one_part_of_a_file(self):
        text = "[Globals]\nport=3389\n#crypt_level=low\n\n[Xorg]\nport=-1\n"
        new = desktop.change(text, "Globals", port="tcp://127.0.0.1:3389", crypt_level="high", more="1")
        self.assertIn("[Globals]\nport=tcp://127.0.0.1:3389\ncrypt_level=high", new)
        self.assertIn("more=1", new.split("[Xorg]")[0])
        self.assertIn("[Xorg]\nport=-1\n", new)


class NotAnyMore(unittest.TestCase):
    def test_what_it_learned_is_no_longer_refused(self):
        for line in ("make a wifi hotspot", "set up a remote desktop", "domain controller", "terraform", "ansible playbook", "add a github runner", "update the bios", "kubernetes namespaces", "helm chart", "make a volume smaller"):
            self.assertIsNone(missing.about(line), line)
        for line in ("set up ceph", "selinux", "flatpak apps", "add a dns record at route53"):
            self.assertTrue(missing.about(line), line)


class Recordings(unittest.TestCase):
    def test_the_person_is_who_had_the_number_that_day(self):
        self.assertEqual(limits.whose("20270101-060719-0-6626-0-anna-b.c.cast"), "anna-b.c")
        self.assertEqual(limits.whose("20270101-060719-0-6626-0.cast"), "root")                 # from before 1.0
        self.assertEqual(limits.whose("20270101-060719-0-6626-0-.cast"), "root")
        self.assertEqual(limits.whose("20270101-060719-0-6626-4012345.cast"), "4012345")
        self.assertEqual(limits.whose("notes.cast"), "?")


class Times(unittest.TestCase):
    def test_a_calendar_of_systemd_in_plain_words(self):
        for text, words in (("*-*-* *:00:00", "every hour"), ("hourly", "every hour"), ("*-*-* *:17:00", "every hour at minute 17"), ("*-*-* *:00/5:00", "every 5 minutes"), ("*-*-* *:0/1", "every minute"),
                            ("*-*-* 06,18:00:00", "every day at 06:00 and 18:00"), ("Sun *-*-* 03:10:00", "every Sunday at 03:10"), ("*-*-* *:03/5:00", "*-*-* *:03/5:00")):
            self.assertEqual(jobs.calendar_words(text), words)


class SmallerVolume(unittest.TestCase):
    def test_a_volume_inside_a_disk_image_is_seen(self):
        """j++ leaves out the images of snap packages, but not a volume that lies in an image and is in use."""
        out = json.dumps({"blockdevices": [
            {"name": "/dev/loop1", "type": "loop", "size": 5, "fstype": "squashfs", "mountpoint": "/snap/core/1"}, {"name": "/dev/loop2", "type": "loop", "size": 0},
            {"name": "/dev/loop7", "type": "loop", "size": 9, "fstype": "LVM2_member", "mountpoint": None, "children": [{"name": "/dev/mapper/a-b", "type": "lvm", "size": 7, "fstype": "ext4", "mountpoint": "/srv/b"}]}]})
        with mock.patch.object(system, "run", lambda *a, **k: (0, out)):
            self.assertEqual([(b["name"], b.get("mountpoint"), b["parent"]) for b in upkeep.blocks()], [("/dev/loop7", None, None), ("/dev/mapper/a-b", "/srv/b", "/dev/loop7")])

    def test_the_smallest_size_is_read_in_any_order(self):
        """resize2fs says its own version beside the answer, before or after it."""
        for out in ("resize2fs 1.47.2 (1-Jan-2025)\nEstimated minimum size of the filesystem: 7328\n", "Estimated minimum size of the filesystem: 7328\nresize2fs 1.47.2 (1-Jan-2025)\n\n"):
            self.assertEqual(storage.smallest(out), 7328)
        self.assertIsNone(storage.smallest("resize2fs: Bad magic number in super-block"))


if __name__ == "__main__":
    unittest.main()
