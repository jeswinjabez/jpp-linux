"""The line at the top and the one under it: the settings icon, the alerts, and an orange Back on every screen but the first."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from test_mouse import app, code, find
from jpp import kernel, match, menus, settings, spec, system, theme
from jpp.steps import ACTIONS
from jpp.ui import Place

SIZES = ((18, 50), (24, 80), (42, 124))


def shown_with(a, does, ask):
    """Open something, click on a spot of the line at the top while it is open, and give back what it answers."""
    y, x = [], []
    draw = a.scr.get_wch

    def key():
        if not a.scr.keys and not y:
            at = spot(a, does)
            y.append(at[0]), x.append(at[1])
            a.scr.keys = code("left", at[0], at[1])
        return draw()
    with mock.patch.object(a.scr, "get_wch", side_effect=key):
        return ask()


def spot(a, does):
    """Where on the screen something is that a click starts."""
    return next(((y, x0) for y, x0, x1, d in a.hot if d == does), None)


class Back(unittest.TestCase):
    def look(self, a, where):
        """There is one orange Back near the top, and it stands for Esc."""
        row, x = find(a, theme.asc("\u25c4") + " Back")
        self.assertLess(row, 8, where)
        self.assertIn(a.under(row, x), (("key", "esc"), ("key", "^b")), where)

    def test_every_screen_has_it_but_the_first(self):
        for size in SIZES:
            a = app(*size)
            a.draw()
            self.assertNotIn(" Back ", a.scr.text())
            for place in match.SCREENS:
                a.stack = a.way_to(place)
                a.draw()
                self.look(a, (size, place))
                y, x = spot(a, ("key", "esc"))
                before = len(a.stack)
                a.scr.keys, a.scr.ends = code("left", y, x + 1), True
                with self.assertRaises(SystemExit):
                    a.loop()
                self.assertEqual(len(a.stack), before - 1, place)

    def test_lists_pages_forms_and_questions(self):
        asks = {"list": lambda a: a.choose("Updates waiting", ["nginx", "curl"]), "page": lambda a: a.page("Uptime", "5 days"), "question": lambda a: a.ask("Which name?"),
                "yes or no": lambda a: a.confirm("Restart nginx?", ["This runs: x"], 1)}
        for size in SIZES:
            for name, ask in asks.items():
                a = app(*size)
                shown = []
                a.stack = a.way_to("go:Keep it running/Updates and sources")
                draw = a.scr.refresh
                a.scr.refresh = lambda: (shown.append(a.scr.text()), draw() if callable(draw) else None)
                with mock.patch.object(a, "getkey", side_effect=lambda a=a: (self.look(a, (size, name)), "esc")[1]):
                    self.assertFalse(ask(a), name)

    def test_with_something_typed_a_click_on_it_goes_back_at_once(self):
        a = app(24, 80)
        a.stack = a.way_to("go:Security/Firewall")
        a.draw()
        y, x = spot(a, ("key", "esc"))
        a.scr.keys, a.scr.ends = ["p", "o", *code("left", y, x + 1)], True
        with self.assertRaises(SystemExit):
            a.loop()
        self.assertEqual((a.stack[-1].crumbs, a.buf), (["j++", "Security"], ""))
        with mock.patch.object(a, "getkey", side_effect=["p", "o", "esc", SystemExit]), self.assertRaises(SystemExit):     # the key only empties the box
            a.loop()
        self.assertEqual((a.stack[-1].crumbs, a.buf), (["j++", "Security"], ""))
        a.scr.keys = ["n", "g", *code("left", y, x + 1)]
        self.assertIsNone(a.choose("Pick", ["nginx", "curl"]))
        self.assertEqual(a.scr.escs, 0)


class Icon(unittest.TestCase):
    def test_it_is_on_every_screen_and_opens_settings(self):
        for size in SIZES:
            a = app(*size)
            for place in [None, "go:Settings/System", *list(match.SCREENS)[::7]]:
                a.stack = a.way_to(place) if place else [a.home()]
                a.draw()
                self.assertIn(theme.S["gear"], a.scr.lines()[0], (size, place))
                y, x = spot(a, ("place", ["j++", "Settings"]))
                self.assertEqual((y, a.scr.lines()[0][x]), (0, theme.S["gear"]))
                was = [s.crumbs for s in a.stack]
                a.scr.keys, a.scr.ends, a.last_click = code("left", y, x), True, (0, 0, 0)
                with self.assertRaises(SystemExit):
                    a.loop()
                self.assertEqual(a.stack[-1].crumbs, ["j++", "Settings"])
                if not (place or "").startswith("go:Settings"):
                    a.go_back()                                   # and then on where they were
                    self.assertEqual([s.crumbs for s in a.stack], was)

    def test_it_closes_what_is_open(self):
        a = app(24, 80)
        a.draw()
        shown_with(a, ("place", ["j++", "Settings"]), lambda: a.page("Uptime", "5 days"))
        self.assertIsInstance(a.pending, Place)
        self.assertEqual(a.pending.crumbs, ["j++", "Settings"])

    def test_the_alerts_open_from_every_screen(self):
        a = app(42, 124)
        with mock.patch.object(a, "alerts", return_value=2):
            a.stack = a.way_to("go:Network/DNS")
            a.draw()
            y, x = find(a, "2 alerts")
            self.assertEqual(y, 0)
            a.scr.keys, a.scr.ends = code("left", y, x), True
            with mock.patch.object(a, "run_action") as run, self.assertRaises(SystemExit):
                a.loop()
            run.assert_called_once_with("alerts.current")
            self.assertEqual(a.stack[-1].crumbs, ["j++", "Network", "DNS"])
            a.scr.ends = False
            self.assertIsNone(shown_with(a, ("open", "alerts"), lambda: a.choose("Pick", ["one"])))
            self.assertEqual(a.pending, "alerts")

    def test_words_and_the_letter(self):
        for text in ("settings", "S", "open settings", "go to settings"):
            a = app(24, 80)
            a.handle_text(text)
            self.assertEqual(a.stack[-1].crumbs, ["j++", "Settings"], text)


class Settings(unittest.TestCase):
    def test_every_card_has_a_job_or_a_value(self):
        for s in spec.SETTINGS["subs"]:
            self.assertIn(s["name"], [*settings.VALUES, "Advanced"])
            for o in s["options"]:
                self.assertIn(o["action"], ACTIONS)
        home = {o["action"] for a, _, o in spec.every() if a is not spec.SETTINGS}
        self.assertLessEqual({o["action"] for s in spec.SETTINGS["subs"] for o in s["options"]}, home)          # each one has its place in a box too
        self.assertLessEqual({k for k in settings.VALUES if "." in k}, {o["action"] for s in spec.SETTINGS["subs"] for o in s["options"]} | {"net.links"})

    def test_values_never_break_and_come_in_the_background(self):
        for key in settings.VALUES:
            found = settings.worked_out(key)
            self.assertTrue(found is None or found[0] and all(isinstance(t, str) and t for t in found[0]) and found[1] in ("", "green", "yellow", "red", "faint"), key)
        now, slow = settings.Now(), threading.Event()
        with mock.patch.dict(settings.VALUES, {"sys.zone": lambda: (slow.wait(5), "Asia/Kolkata")[1], "sys.time": lambda: 1 / 0}):
            begun = time.monotonic()
            self.assertEqual(now.get("sys.zone")[0], [theme.asc("\u2026")])
            now.get("sys.time")
            self.assertLess(time.monotonic() - begun, 1)
            slow.set()
            for _ in range(100):
                if not now.at_work:
                    break
                time.sleep(0.02)
            self.assertEqual(now.get("sys.zone"), (["Asia/Kolkata"], ""))
            self.assertIsNone(now.get("sys.time"))
        self.assertIsNone(now.get("no.such"))

    def test_the_page_about_this_server(self):
        a = app(42, 124)
        with mock.patch.object(a, "page") as page:
            a.run_action("set.about")
        title, text = page.call_args.args
        self.assertEqual(title, "About this server")
        for head in ("## This server", "## Processor", "## Memory", "## Debian"):
            self.assertIn(head, text)
        self.assertRegex(text, r"Cores +\d")
        self.assertRegex(text, r"Kernel +\d")

    def plan(self, a, job, picks=(), typed="", **files):
        """What a job would do: its plan."""
        got = []
        with mock.patch.object(settings, "carry_out", side_effect=lambda ui, title, plan, done, *r, **k: got.append((title, [p for p in plan if p], done))), \
                mock.patch.object(settings, "read", side_effect=lambda ui, path: files.get(os.path.basename(path).replace(".", "_"))):
            a.typed = typed
            a.running = job
            with mock.patch.object(a, "choose", side_effect=list(picks)):
                a.run_action(job, None, {})
        return got[0] if got else None

    def test_the_power_button_and_the_lid(self):
        a = app(24, 80)
        with mock.patch.object(settings, "logind", return_value={}):
            title, plan, done = self.plan(a, "power.lid", typed="keep running when the lid is closed", jpp_conf="[Login]\nHandlePowerKey=ignore\n")
        self.assertIn("HandlePowerKey=ignore\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleLidSwitchDocked=ignore\n", plan[0].text)
        self.assertEqual(plan[1].undo, [plan[1].shell])
        with mock.patch.object(settings, "may_sleep", return_value=True):
            title, plan, done = self.plan(a, "power.sleep", typed="never let the server sleep")
        self.assertTrue(plan[0].shell.startswith("systemctl mask sleep.target"))
        self.assertTrue(plan[0].undo[0].startswith("systemctl unmask sleep.target"))

    def test_the_last_file_counts_for_the_button(self):
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("a", "[Login]\n#HandlePowerKey=poweroff\nHandlePowerKey=reboot\n"), ("b", "HandlePowerKey = ignore\n")):
                with open(f"{d}/{name}", "w") as f:
                    f.write(text)
            with mock.patch.object(settings.glob, "glob", return_value=[f"{d}/a", f"{d}/b"]):
                self.assertEqual(settings.logind()["HandlePowerKey"], "ignore")

    def test_ipv6(self):
        a = app(24, 80)
        with mock.patch.object(settings, "six", return_value=True), mock.patch.object(kernel, "own_settings", return_value={"vm.swappiness": "10"}), mock.patch.object(system, "client_ip", return_value="10.0.0.5"):
            title, plan, done = self.plan(a, "net.ipv6")
            self.assertIn("vm.swappiness = 10\nnet.ipv6.conf.all.disable_ipv6 = 1\n", plan[1].text)
            self.assertIn("all.disable_ipv6=0", plan[0].undo[0])
        with mock.patch.object(settings, "six", return_value=True), mock.patch.object(system, "client_ip", return_value="2001:db8::5"):
            self.assertIsNone(self.plan(a, "net.ipv6"))
            self.assertIn("lock you out", a.msg)

    def test_the_right_button(self):
        a = app(42, 124)
        a.stack = a.way_to("go:Settings/Time and language")
        title, entries, area, screen = menus.screen_jobs(a)
        self.assertEqual((area, screen), ("Settings", "Time and language"))


if __name__ == "__main__":
    unittest.main()
