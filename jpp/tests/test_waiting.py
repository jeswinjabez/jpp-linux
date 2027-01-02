"""What the thousand checks before 1.0 found: the screen lives on while j++ waits, what was begun is finished or taken back, red
questions need two steps and no typing, and some smaller things."""
import errno
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import QuietApp
from jpp import app as app_, browser, folders, homeboxes, match, mine, network, places, steps, system, theme, upkeep
from test_browser import look, text
from test_mouse import Layers, app, code, find


class Later(Layers):
    """Keys that come only after some time, like from a person. keys: [(seconds after the start, key)]"""

    def __init__(self, rows, cols, keys):
        super().__init__(rows, cols, [])
        self.began, self.later = time.monotonic(), list(keys)

    def get_wch(self):
        import curses
        if self.later and time.monotonic() - self.began >= self.later[0][0]:
            return self.later.pop(0)[1]
        raise curses.error("no input")


class Waiting(unittest.TestCase):
    def setUp(self):
        for name in ("MEANWHILE", "CARRYING"):
            self.addCleanup(setattr, system, name, getattr(system, name))
        for name, says in (("isendwin", False), ("curs_set", 0), ("doupdate", None)):
            patch = mock.patch(f"curses.{name}", return_value=says)
            patch.start()
            self.addCleanup(patch.stop)

    def app(self, *keys):
        a = app(42, 124)
        a.scr = Later(42, 124, keys)
        a.changed = False
        a.draw()
        system.MEANWHILE = a.breathe
        return a

    def test_esc_ends_a_job_that_only_looks(self):
        a, after = self.app((0.3, "\x1b")), []

        def job():
            a.say("Looking...")
            system.run(["sleep", "20"])
            after.append(1)
        began = time.monotonic()
        a.safely(job)
        self.assertLess(time.monotonic() - began, 2)
        self.assertEqual((after, a.msg, a.jobs), ([], "", 0))
        a.safely(lambda: system.rest(0.05))                # and the next one runs as usual

    def test_a_click_on_back_does_the_same(self):
        a = self.app()
        a.stack.append(a.area_screen(app_.spec.AREAS[0]))
        a.draw()
        y, x = find(a, " Back")
        a.scr.later = [(0.2, ch) for ch in code("left", y, x + 2)]
        began = time.monotonic()
        a.safely(lambda: system.run(["sleep", "20"]))
        self.assertLess(time.monotonic() - began, 2)

    def test_the_clock_goes_on(self):
        a = self.app()
        with mock.patch("jpp.daytime.text", side_effect=lambda: f"12:00:{int(time.monotonic() * 10) % 60:02d}"):
            a.draw()
            before = re.search(r"12:00:\d\d", a.scr.text()).group()
            system.run(["sleep", "0.5"])
            self.assertNotEqual(re.search(r"12:00:\d\d", a.scr.text()).group(), before)

    def test_what_is_typed_meanwhile_counts_afterwards(self):
        a = self.app((0.1, "a"), (0.15, "b"))
        a.safely(lambda: system.run(["sleep", "0.5"]))
        self.assertEqual([a.getkey(), a.getkey(), a.getkey()], ["a", "b", None])

    def test_a_change_is_not_left_half_done(self):
        a = self.app((0.2, "\x1b"))
        a.sure = lambda *k, **m: True
        with tempfile.TemporaryDirectory() as d, mock.patch("jpp.history.add"), mock.patch.object(a, "ensure_root", return_value=True):
            a.safely(lambda: steps.carry_out(a, "Two steps?", [steps.Run(f"sleep 0.6; touch {d}/one", root=False), steps.Run(f"touch {d}/two", root=False)], "Done.", []))
            self.assertEqual((sorted(os.listdir(d)), a.msg), (["one", "two"], "Done."))

    def test_ctrl_c_stops_a_change_and_takes_it_back(self):
        a = self.app((0.5, "\x03"))
        a.sure = lambda *k, **m: True
        with tempfile.TemporaryDirectory() as d, mock.patch("jpp.history.add") as note:
            a.safely(lambda: steps.carry_out(a, "Two steps?", [steps.Run(f"touch {d}/one", undo=f"rm {d}/one", root=False), steps.Run(f"sleep 20; touch {d}/two", root=False)], "Done.", []))
            self.assertEqual((os.listdir(d), a.msg), ([], "Stopped. Things are back as they were."))
            note.assert_not_called()

    def test_a_lost_connection_doesnt_stop_what_was_begun(self):
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.Popen([sys.executable, "-c", f"import sys, signal; sys.path[:0] = {sys.path[:3]!r}\nfrom jpp import system\nprint('x', flush=True)\n"
                                  f"with system.to_the_end():\n    system.run(['sh', '-c', 'sleep 1; touch {d}/done'])"], stdout=subprocess.PIPE)
            p.stdout.readline()
            time.sleep(0.4)
            p.send_signal(signal.SIGHUP)
            self.assertEqual(p.wait(10), 0)
            p.stdout.close()
            self.assertEqual(os.listdir(d), ["done"])

    def test_esc_and_a_click_that_come_together(self):
        a = app(24, 80, ["\x1b", *code("left", 5, 8)])
        self.assertEqual([a.getkey(), a.getkey()], ["esc", "mouse"])
        self.assertEqual(a.getclick()[:2], (5, 8))
        self.assertEqual(app(24, 80, list("\x1b\x1b[A")).getkey(), "up")            # Alt and an arrow

    def test_no_limit_of_time(self):
        self.assertEqual(system.run(["true"], timeout=None), (0, ""))
        self.assertEqual(system.run(["sleep", "9"], timeout=0.2)[0], 124)


class Red(unittest.TestCase):
    """A question before something is deleted for good."""
    def asked(self, *keys):
        a, left, self.seen = app(24, 100, []), [*keys, "esc"], []
        with mock.patch.object(a, "getkey", side_effect=lambda: (self.seen.append(a.scr.text()), left.pop(0))[1]), mock.patch("time.monotonic", side_effect=iter(range(1, 999))):
            return a.sure("Delete shop?", ["It is gone."], 2)

    def test_two_steps_and_nothing_to_type(self):
        for keys, yes in ((("y",), False), (("y", "y"), True), (("enter", "enter"), False), (("y", "n"), False), (("y", "esc"), False)):
            self.assertEqual(self.asked(*keys), yes, keys)
        self.asked("y")
        for word in ("Type", "type", "asks first"):
            self.assertNotIn(word, "".join(self.seen))
        self.assertEqual(["once more" in s for s in self.seen], [False, True])

    def test_a_double_click_is_one_step(self):
        a = app(24, 100, [])
        with mock.patch.object(a, "getkey", side_effect=["y", "y", "esc"]):
            self.assertFalse(a.sure("Delete shop?", ["It is gone."], 2))


class TheNetwork(unittest.TestCase):
    """What waits for the network without a command of its own."""
    def setUp(self):
        self.was = system.MEANWHILE, system.ASKED

    def tearDown(self):
        system.MEANWHILE, system.ASKED = self.was

    def test_the_screen_lives_on_and_the_answer_comes(self):
        seen = []
        system.MEANWHILE = lambda: seen.append(1)
        self.assertEqual(system.aside(lambda a, b=0: (time.sleep(0.45), a + b)[1])(3, b=4), 7)
        self.assertGreater(len(seen), 2)

    def test_esc_gets_out(self):
        def esc():
            raise system.Left
        system.MEANWHILE, began = esc, time.monotonic()
        with self.assertRaises(system.Left):
            system.aside(time.sleep)(5)
        self.assertLess(time.monotonic() - began, 1)

    def test_what_goes_wrong_is_told(self):
        system.MEANWHILE = lambda: None
        with self.assertRaises(OSError):
            system.aside(open)("/there/is/nothing")

    def test_a_form_asks_the_network_only_once(self):
        asked = []
        system.ASKED = {}
        ask = system.aside(lambda ip: asked.append(ip) or ip[::-1])
        self.assertEqual([ask("1.2"), ask("1.2"), ask("3.4")], ["2.1", "2.1", "4.3"])
        self.assertEqual(asked, ["1.2", "3.4"])

    def test_the_questions_of_a_job_come_without_asking_anybody(self):
        """The search for the questions of a job must not do the job."""
        from jpp import network, websites
        for job, mod, name in (("net.lookupat", network, "ask_one"), ("net.lookup", network.socket, "getaddrinfo"), ("net.owner", network.socket, "gethostbyaddr"), ("sites.domaincheck", websites.socket, "getaddrinfo")):
            if job not in app_.ACTIONS:
                continue
            with self.subTest(job), mock.patch.object(mod, name, side_effect=AssertionError("asked")):
                a = app(24, 80, ["\x1b"] * 9)
                a.safely(lambda job=job: a.run_action(job))
                self.assertNotIn("asked", "\n".join(a.scr.lines()))


class TheWayBack(unittest.TestCase):
    """A change of the network that is being undone runs on by itself."""

    def setUp(self):
        self.ui, self.at = QuietApp(), tempfile.mkdtemp()
        for where in (mock.patch.object(network, "STATE", self.at), mock.patch.object(system, "rest")):
            self.addCleanup(where.stop)
            self.rest = where.start()

    def test_the_next_change_waits_for_it(self):
        answers = ["jpp-net-undo-17.service loaded active running sh back.sh\n"] * 3 + [""]
        with mock.patch.object(network, "look", lambda *a, **k: (True, answers.pop(0))):
            network.settled(self.ui)
        self.assertEqual((answers, self.rest.call_count, len(self.ui.said)), ([], 3, 1))
        self.assertIn("isn't finished yet", self.ui.said[0])

    def test_nobody_waits_for_ever(self):
        with mock.patch.object(network, "look", lambda *a, **k: (True, "jpp-net-undo-17.service loaded active running x")):
            network.settled(self.ui)
        self.assertEqual(self.rest.call_count, 90)

    def test_without_a_change_nothing_is_asked(self):
        os.rmdir(self.at)
        with mock.patch.object(network, "look", side_effect=AssertionError):
            network.settled(self.ui)


class Behind(unittest.TestCase):
    """A question at the bottom, and the cards behind it."""
    def test_a_click_on_a_card_closes_the_question_and_counts(self):
        a = app(24, 80, [])
        a.stack.append(a.area_screen(next(x for x in app_.spec.BOXES if x["name"] == "Keep it running")))
        a.draw()
        y, x = find(a, "Logs")
        a.scr.keys = code("left", y, x + 1)
        self.assertIsNone(a.ask("What goes wrong?", empty=True))
        self.assertEqual((a.getkey(), a.getclick()), ("mouse", (y, x + 1, "click")))

    def test_what_is_typed_already_isnt_lost(self):
        a = app(24, 80, ["a", *code("left", 8, 10), "b", "\n"])
        a.draw()
        self.assertEqual(a.ask("What goes wrong?"), "ab")


class TheReport(unittest.TestCase):
    def test_esc_at_its_question_makes_no_report(self):
        from jpp import report
        ui = mock.Mock()
        ui.ask.return_value = None
        report.create(ui)
        ui.say.assert_not_called()


class Clock(unittest.TestCase):
    """Linux moves its clock when a time zone is set for the first time, where systemd doesn't run as the first program."""
    def moved(self, by, code=0):
        with tempfile.TemporaryDirectory() as d:
            with open(f"{d}/off", "w") as f:
                f.write("0")
            with open(f"{d}/date", "w") as f:
                f.write(f'#!/bin/sh\nnow=$(( $(/bin/date +%s) + $(cat {d}/off) ))\nif [ "$1" = -s ]; then echo $(( ${{2#@}} - now + $(cat {d}/off) )) > {d}/off; else echo $now; fi\n')
            os.chmod(f"{d}/date", 0o755)
            p = subprocess.run(["sh", "-c", upkeep.STEADY.format(f"(echo {by} > {d}/off; exit {code})")], env={"PATH": f"{d}:/usr/bin:/bin"}, capture_output=True, text=True)
            with open(f"{d}/off") as f:
                return int(f.read()), p.returncode, p.stderr

    def test_it_goes_back(self):
        for by in (-19800, 3600):
            off, code_, err = self.moved(by)
            self.assertLess(abs(off), 3)
            self.assertEqual((code_, err), (0, ""))
        self.assertEqual(self.moved(2)[0], 2)                # a small step of the clock is none of our business
        self.assertEqual(self.moved(0, 3)[1], 3)             # and an error stays an error


class Smaller(unittest.TestCase):
    @staticmethod
    def put(path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(data, f)

    def test_two_windows_pin_something(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(mine, PATH=f"{d}/a/settings.json", SECOND=f"{d}/b/favorites.json", _last={}), mock.patch.object(mine, "admins_favorites", return_value=None), \
                mock.patch.object(mine, "UID", os.geteuid()), mock.patch.object(os, "geteuid", return_value=mine.UID or 1000), mock.patch.object(mine, "put", self.put):
            first = mine.load()
            first["favorites"] = ["a"]
            mine.save(first)
            second = {"favorites": ["a", "b"]}               # the other window began with "a", too
            mine.put(mine.PATH, second)
            first["favorites"] = ["a", "c"]
            mine.save(first)
            self.assertEqual(mine.read()["favorites"], ["a", "b", "c"])
            first["favorites"] = ["b", "c"]                  # "a" is taken away here
            mine.save(first)
            self.assertEqual(mine.read()["favorites"], ["b", "c"])

    def test_a_full_disk_has_plain_words(self):
        a = QuietApp()
        a.safely(lambda: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
        self.assertIn("The disk is full", a.msg)
        self.assertNotIn("Errno", a.msg)

    def test_addresses_without_the_program_ip(self):
        rows = {c["ifname"]: c for c in network.from_linux(["-d", "addr", "show"])}
        self.assertEqual([(a["local"], a["prefixlen"]) for a in rows["lo"]["addr_info"] if a["family"] == "inet"], [("127.0.0.1", 8)])

    def test_the_best_job_is_on_top(self):
        for said, job in (("who is logged in right now", "users.who"), ("show the last errors", "logs.errors"), ("start a container with nginx", "apps.new"), ("start the container shop", "apps.start"), ("stop a program that hangs", "proc.close"),
                          ("what uses the most space", "disks.biggest")):
            self.assertEqual(match.match(said)[0][0][1], job, said)
        self.assertEqual([said for _, job, said in match.understand("stop a program that hangs") if job == "proc.close"], [{}])

    def test_sql_without_a_database(self):
        a = QuietApp()
        with mock.patch.object(a, "has_databases", return_value=False):
            self.assertTrue(a.real_sql("insert into orders values (1)"))
            self.assertFalse(a.real_sql("delete the file orders.txt"))
            self.assertFalse(a.real_sql("delete from people where name = 'anita'"))

    def test_back_in_folders_is_where_somebody_came_from(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            for name in ("one/two", "other"):
                os.makedirs(f"{d}/{name}")
            w = folders.Window(app(42, 124), places.Folder(f"{d}/one"))
            w.look()
            w.press("^b", [], None, 1)                        # the box Up
            self.assertEqual(w.src.path, d)
            w.go(places.Folder(f"{d}/other"))
            self.assertEqual(w.tools([], [])[0][1], "esc")
            w.press("esc", [], None, 1)
            self.assertEqual(w.src.path, d)
            self.assertFalse(w.press("esc", [], None, 1))
            self.assertEqual(w.src.path, f"{d}/one")
            self.assertTrue(w.press("esc", [], None, 1))      # and then the window closes: never endless

    def test_no_number_before_it_is_known(self):
        a = app(42, 124)
        m = a.live.pulse.here
        m.facts = {}
        said = a.scr.text() if a.draw() else a.scr.text()
        for word in ("RUNNING", "STOPPED", "VMS", "PODS"):
            self.assertRegex(re.sub(r"[^\S\n]+", " ", said), rf"{word}", word)
        b = homeboxes
        self.assertEqual(b.count(None), "-")
        self.assertFalse(m.known)


class Web(unittest.TestCase):
    def setUp(self):
        self.ui = app(42, 124)
        self.addCleanup(theme.characters, "square")

    def test_a_label_at_the_edge_begins_further_left(self):
        sheet = browser.draw(self.ui, look(labels=[[116 * 8, 24, 24, "Toolbar", "b", 0]]), [], 122, 10)
        self.assertIn("Toolbar", "\n".join(text(sheet)))

    def test_a_dark_even_ground_is_no_pattern_of_dots(self):
        self.ui.colours = mock.Mock(depth=256, free=lambda a, b: a)
        sheet = browser.Sheet(self.ui, 20, 10)
        night = [[(18, 32, 48)] * 40 for _ in range(40)]
        browser.paint(sheet, night, [(0, 0, 160, 160, "")], True)
        self.assertEqual(sheet.cells, {})

    def test_websites_with_rarer_ends(self):
        for name in ("hex.pm", "pub.dev", "crates.io", "xkcd.com/1"):
            self.assertTrue(browser.is_address(name), name)
        for name in ("readme.md", "backup.sh", "main.rs", "tool.py", "nginx.conf", "id.pub"):
            self.assertFalse(browser.is_address(name), name)

    def test_the_typed_address_stays_when_a_page_cant_open(self):
        w = browser.Window(self.ui, mock.Mock(_talk=None, gone=False))
        w.pages, w.cols, w.rows, w.asked = [mock.Mock(loading=False, stale=False)], 122, 30, "https://nothing.example/"
        w.look, w.sheet = look(url="chrome-error://chromewebdata/"), browser.draw(self.ui, look(), [], 122, 30)
        with mock.patch.object(w, "refresh"):
            w.draw()
        self.assertIn("https://nothing.example/", self.ui.scr.text())
        self.assertNotIn("chrome-error", self.ui.scr.text())


if __name__ == "__main__":
    unittest.main()
