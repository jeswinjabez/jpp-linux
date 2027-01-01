"""The jobs out of the 800 daily tasks: what can be checked without a server."""
import re
import time
import unittest
from unittest import mock

from helpers import QuietApp
from jpp import appshop, chores, match, sitemore, spec, spec_daily, spec_one, steps, system


class Chores(unittest.TestCase):
    def test_new_names_for_many_files(self):
        new = chores.renamed
        self.assertEqual(new(["IMG 1.JPEG", "b"], "replace", "IMG", "sea"), ["sea 1.JPEG", "b"])
        self.assertEqual(new(["a.txt", "b"], "front", "x-"), ["x-a.txt", "x-b"])
        self.assertEqual(new(["a.txt", "b", ".hidden"], "end", "-old"), ["a-old.txt", "b-old", ".hidden-old"])
        self.assertEqual(new(["z.jpg", "k.png"], "number", "sea"), ["sea-001.jpg", "sea-002.png"])
        self.assertEqual(new([str(n) for n in range(1000)], "number", "a")[-1], "a-1000")
        self.assertEqual(new(["My Film.MKV"], "small"), ["my-film.mkv"])
        self.assertEqual(new(["a.JPEG", "b.png", "c"], "ending", "jpeg", ".jpg"), ["a.jpg", "b.png", "c"])

    def test_passwords_in_etc_stay_hidden(self):
        text = chores.hide("+password=Secret-1\n-db_token: Secret-2\n colour=blue\n+anita:$y$j9T$Secret-3:19000:0:99999:7:::\n+api_key = Secret-4")
        self.assertNotIn("Secret", text)
        self.assertIn("colour=blue", text)
        self.assertIn("anita:(hidden):19000", text)

    def test_two_versions(self):
        text = sitemore.split_text("shop.test", 10, "127.0.0.1:3000", "127.0.0.1:3001")
        self.assertIn("10% jpp_new_shop_test;\n    * jpp_old_shop_test;", text)
        self.assertIn("server 127.0.0.1:3001;", text)
        for share, only in ((0, "old"), (100, "new")):
            self.assertIn(f"{{\n    * jpp_{only}_shop_test;\n}}", sitemore.split_text("shop.test", share, "a:1", "b:2"))
        self.assertEqual(sitemore.PASS.sub(lambda m: m.group(1) + "$x" + m.group(3), "proxy_pass http://127.0.0.1:3000;"), "proxy_pass http://$x;")

    def test_only_own_websites_are_tested(self):
        here = [(2, 1, 6, "", ("127.0.0.1", 0))]
        away = [(2, 1, 6, "", ("93.184.216.34", 0))]
        with mock.patch.object(sitemore.socket, "getaddrinfo", return_value=here), mock.patch.object(system, "run", return_value=(0, "10.0.0.5 \n")):
            self.assertIsNone(sitemore.own_site("http://localhost/"))
            self.assertIn("whole address", sitemore.own_site("localhost"))
        with mock.patch.object(sitemore.socket, "getaddrinfo", return_value=here + away), mock.patch.object(system, "run", return_value=(0, "10.0.0.5 \n")):
            self.assertIn("isn't on this server", sitemore.own_site("https://example.com/"))
        with mock.patch.object(sitemore.socket, "getaddrinfo", side_effect=OSError):
            self.assertIn("isn't on this server", sitemore.own_site("https://nowhere.test/"))

    def test_the_status_page(self):
        now = time.time()
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        page = sitemore.draw("Ours <b>", [("shop", True), ("blog", False)], {"shop": {day: [10, 10]}, "blog": {day: [5, 10]}}, now)
        for part in ("Ours &lt;b&gt;", "blog does not answer right now", "100.00% of the time", "50.00% of the time", f"{day}: 50.00%"):
            self.assertIn(part, page)
        self.assertEqual(page.count("<i "), 120)
        self.assertIn("Everything works", sitemore.draw("x", [("shop", True)], {}, now))

    def test_how_much_downtime_is_left(self):
        may, used = sitemore.left(99.9, 99.95)
        self.assertAlmostEqual(may, 43.2)
        self.assertAlmostEqual(used, 21.6)

    def test_ranges_for_docker(self):
        self.assertIsNone(sitemore.is_range("10.200.0.0/16"))
        for bad in ("8.8.0.0/16", "10.1.1.0/24", "10.1.1.1/16", "soup"):
            self.assertTrue(sitemore.is_range(bad), bad)

    def test_every_new_job_is_on_a_screen(self):
        jobs = [j["action"] for part in (spec_daily.MORE, spec_daily.ON, spec_one.MORE, spec_one.ON) for rows in part.values() for j in rows]
        screens = {s["name"]: {o["action"] for o in s["options"] + s["more"]} for a in spec.AREAS for s in a["subs"]}
        self.assertEqual(len(jobs), len(set(jobs)))
        for name in [*spec_daily.MORE, *spec_daily.ON, *spec_one.MORE, *spec_one.ON]:
            self.assertIn(name, screens)
        for j in jobs:
            self.assertIn(j, steps.ACTIONS)
        self.assertEqual([k for k in [*spec_daily.SAYINGS, *spec_one.SAYINGS, *spec_one.MOVED] if k not in spec.JOBS], [])

    def test_no_name_out_of_a_sentence_without_one(self):
        for line, job in (("make a symbolic link", "files.link"), ("replace a word in a file", "text.replace"), ("run a script when a file is uploaded", "onfile.add"), ("hold back a package", "updates.hold"),
                          ("restore a docker volume", "volumes.restore"), ("push an image to the registry", "registry.push")):
            self.assertEqual(match.understand(line)[0][1], job, line)
            self.assertEqual(match.names_in(line, job), (None, {}), line)
        self.assertEqual(match.names_in("which groups is hanna in", "groups.show"), ("hanna", {"person": "hanna"}))

    def test_lines_that_only_look_like_linux(self):
        for line in ("read /etc/fstab", "tail -f a log file"):
            self.assertFalse(match.is_linux(line), line)
        with mock.patch.object(match, "is_program", lambda w: w in ("tail", "strace")):
            for line in ("tail -f /var/log/syslog", "strace", "strace -p 5"):
                self.assertTrue(match.is_linux(line), line)

    def test_ready_made_apps_are_whole(self):
        for key, (title, what, image, inside, usual, folders, settings, more, first) in appshop.SHOP.items():
            self.assertRegex(key, r"^[a-z0-9-]+$")
            self.assertRegex(image, r":[\w.-]+$")
            self.assertTrue(title and what and first and 0 < inside < 65536 and 0 < usual < 65536, key)
            self.assertFalse(first.endswith("."), key)
            self.assertTrue(all("\n" not in v for v in settings.values()), key)
        ports = [v[4] for v in appshop.SHOP.values()] + [int(p) for v in appshop.SHOP.values() for p in set(re.findall(r"-p (\d+):", v[7])) if int(p) > 1023]
        self.assertEqual(len(ports), len(set(ports)), sorted(p for p in ports if ports.count(p) > 1))
        self.assertTrue(set(appshop.ALSO.values()) | set(appshop.PAGE) | set(appshop.COMMAND) | set(appshop.NO_PAGE) | appshop.ALONE <= set(appshop.SHOP))

    def test_loading_settings_again_comes_last_when_a_step_is_taken_back(self):
        """The old value first, and then the program reads it: also when the undo text differs from the command."""
        ran = []
        ui = QuietApp()
        ui.capture = lambda cmd, **k: (ran.append(cmd if isinstance(cmd, str) else " ".join(cmd)), (1 if "breaks" in str(cmd) else 0, ""))[1]
        ui.confirm = lambda *a, **k: True
        ui.fail = lambda *a, **k: None
        plan = [steps.Run("set new", undo="set old"), steps.Run(["db"], data="reload", undo="echo reload | db", again=True), steps.Run("breaks")]
        self.assertFalse(steps.carry_out(ui, "Try?", plan, "Done"))
        text = " ".join(ran)
        self.assertLess(text.index("set old"), text.rindex("echo reload | db"))


if __name__ == "__main__":
    unittest.main()
