"""The line at the top, like Home > Security > Security updates: it shows the whole address, and a click on a name goes there."""
import curses
import unittest
from unittest import mock

from test_mouse import Layers, code
from test_screens import SIZES, make
from jpp import favorites, match, menus, spec, theme
from jpp.steps import ACTIONS

UPDATES = ["j++", "Security", "Security updates"]


class Hand(Layers):
    """Somebody at the keyboard who looks at the screen first. steps: keys, ("click" or "right", a word in the line at
    the top), or a function that looks at the screen."""

    def __init__(self, rows, cols, steps):
        super().__init__(rows, cols, [])
        self.steps, self.ends = list(steps), True

    def get_wch(self):
        while not self.keys and self.steps:
            step = self.steps.pop(0)
            if callable(step):
                step()
            elif isinstance(step, tuple):
                line = self.lines()[0]                              # the address stands in the first row
                assert step[1] in line, f"{step[1]} isn't in {line!r}"
                self.keys = code({"click": "left"}.get(step[0], step[0]), 0, line.index(step[1]) + 1) * (2 if step[0] == "left" else 1)
            else:
                self.keys = list(step)
        return super().get_wch()


class Address(unittest.TestCase):
    def go(self, *steps, size=(24, 80), start=None):
        a = make(*size)
        a.stack = [a.home()] if start is None else a.way_to(start)
        a.scr = Hand(*size, [s(a) if getattr(s, "wants_app", False) else s for s in steps])
        with self.assertRaises(SystemExit):
            a.loop()
        self.assertFalse(a.scr.steps, "not everything was done")
        return a

    def test_every_name_goes_to_its_screen(self):
        """From every screen, to every screen above it."""
        for place in match.SCREENS:
            a = make()
            whole = a.way_to(place)
            for n, scr in enumerate(whole):
                a.stack = list(whole)
                a.draw()
                spot = next(s for s in a.spots if s[2] == scr.crumbs)
                self.assertEqual(a.scr.lines()[0][spot[0] + a.left:spot[1] + a.left], (["Home"] + scr.crumbs[1:])[-1], place)
                a.go_to(spot[2])
                self.assertEqual([s.crumbs for s in a.stack], [s.crumbs for s in whole[:n + 1]])

    def test_one_click_on_cards(self):
        for word, there in (("Home", ["j++"]), ("Security", ["j++", "Security"])):
            a = self.go(("click", word), start="go:Security/Security updates")
            self.assertEqual((a.stack[-1].crumbs, a.msg), (there, ""))

    def test_a_double_click_goes_no_further(self):
        for size in SIZES:
            a = self.go(("left", "Security"), start="go:Security/Security updates", size=size)
            self.assertEqual(a.stack[-1].crumbs, ["j++", "Security"], size)

    def test_the_open_screen_stays(self):
        a = make()
        a.stack = a.way_to("go:Network/VPN")
        a.msg = "The VPN is on."
        a.go_to(["j++", "Network", "VPN"])
        self.assertEqual((a.stack[-1].crumbs[-1], a.msg), ("VPN", "The VPN is on."))

    def test_more_and_favorites(self):
        a = make()
        a.stack = a.way_to("go:Network")
        a.stack.append(a.more_screen(a.stack[-1], spec.BY_NAME["Network"]["more"]))
        a.draw()
        self.assertEqual([s[2] for s in a.spots], [["j++"], ["j++", "Network"], ["j++", "Network", "More"]])
        a.go_to(["j++", "Network"])
        self.assertEqual(len(a.stack), 2)
        a.stack = [a.home(), favorites.screen(a)]
        a.running = "updates.secwait"                           # Esc goes back to the favorites, so the address says so
        self.assertEqual(a.where(), ["j++", "Favorites"])
        self.assertTrue(a.is_place(["j++", "Favorites"]))

    # ---------- out of a list, a page, a question ----------
    def job(self, fn, *steps, start=None, size=(24, 80)):
        """Run fn as the job "Security updates waiting", found from the search box of the home screen."""
        with mock.patch.dict(ACTIONS, {"updates.secwait": lambda ui, target=None, **said: fn(ui)}):
            return self.go("security updates waiting\n", "\n", *steps, start=start, size=size)

    def test_the_whole_address_after_a_search(self):
        seen = []
        for fn in (lambda ui: ui.page("Waiting", "nothing"), lambda ui: ui.choose("Waiting", ["one", "two"]),
                   lambda ui: ui.sure("Go on?", ["now"], 1), lambda ui: ui.ask("Which one?")):
            for start in (None, "go:Security", "go:Security/Security updates"):
                a = make()
                a.stack = [a.home()] if start is None else a.way_to(start)
                a.scr = Hand(24, 80, ["security updates waiting\n", "\n", lambda: seen.append(a.scr.lines()[0])])
                with mock.patch.dict(ACTIONS, {"updates.secwait": lambda ui, target=None, **said: fn(ui)}), self.assertRaises(SystemExit):
                    a.loop()
        self.assertEqual(len(seen), 12)
        for line in seen:
            self.assertRegex(line, "Home . Security . Security updates")
            self.assertEqual(line.count("Security updates"), 1, line)

    def test_a_click_leaves_everything(self):
        def twice(ui):
            while True:
                if ui.choose("Waiting", ["one", "two"]) is None:
                    return
                ui.page("One", "text")
        for name, fn in {"page": lambda ui: ui.page("Waiting", "text"), "list": lambda ui: ui.choose("Waiting", ["one"]),
                         "ask": lambda ui: ui.ask("Which one?"), "sure": lambda ui: self.assertFalse(ui.sure("Go on?", ["now"], 1)),
                         "red": lambda ui: self.assertFalse(ui.sure("Go on?", ["now"], 2, "web1")), "twice": twice}.items():
            for word, there in (("Home", ["j++"]), ("Security", ["j++", "Security"])):
                more = ["\n"] if name == "twice" else []
                a = self.job(fn, *more, ("click", word))
                self.assertEqual((a.stack[-1].crumbs, a.msg, a.pending), (there, "", None), name)

    def test_nothing_is_cut_off(self):
        """A page in the middle of a job: what comes after it still happens, and what it says stays on the screen."""
        done = []

        def fn(ui):
            ui.page("Your new key", "abc")
            done.append(ui.sure("Restart it now?", ["It takes a second."], 1))
            ui.say("It is new now.")
        a = self.job(fn, ("click", "Home"), "y")
        self.assertEqual((done, a.stack[-1].crumbs, a.msg), ([True], ["j++"], "It is new now."))

    def test_a_form(self):
        a = self.go("add a person\n", "\n", "ann", ("click", "People and access"))
        self.assertEqual((a.stack[-1].crumbs, a.msg, a.form), (["j++", "People and access"], "", None))

    def test_an_open_folder(self):
        for word, there in (("Home", ["j++"]), ("Files and storage", ["j++", "Files and storage"]), ("Browse files", ["j++", "Files and storage", "Browse files"])):
            with mock.patch("curses.raw"), mock.patch("curses.noraw"), mock.patch("curses.cbreak"):
                a = self.go("/usr/share\n", ("click", word), size=(24, 100))
            self.assertEqual((a.stack[-1].crumbs, a.backdrop), (there, None))

    def test_with_the_menu_open(self):
        """The right-click menu closes, and the same click goes on."""
        a = self.job(lambda ui: ui.choose("Waiting", ["one", "two"]), ("right", "Home"), ("click", "Home"))
        self.assertEqual(a.stack[-1].crumbs, ["j++"])

    # ---------- with the arrows ----------
    def test_the_arrows_from_every_screen(self):
        """Up until the line at the top, then to a name, then Enter."""
        for size in SIZES:
            for place in ("go:Security/Security updates", "go:Databases/Databases"):
                names = make(*size).way_to(place)
                for n, scr in enumerate(names[:-1]):
                    a = self.go([curses.KEY_UP] * 12 + [curses.KEY_RIGHT] * n + ["\n"], start=place, size=size)
                    self.assertEqual((a.stack[-1].crumbs, a.aim), (scr.crumbs, None), (size, place))

    def test_the_way_up_goes_past_the_box(self):
        """From a card to the box with the disk and the memory, and from there to Home."""
        seen = []

        def look(a):
            def see():
                seen.append((a.stack[-1].sel, a.aim))
            see.wants_app = False
            return see
        look.wants_app = True
        steps = [step for _ in range(12) for step in ([curses.KEY_UP], look)]
        self.go(*steps, start="go:Security/Security updates")
        self.assertIn((0, None), seen)
        self.assertEqual(seen[-1], (0, 0))
        self.assertLess(seen.index((0, None)), seen.index((0, 0)))

    def test_down_and_other_keys_leave_the_line(self):
        up = [curses.KEY_UP] * 12
        a = self.go(up + [curses.KEY_DOWN], start="go:Security")
        self.assertEqual((a.aim, a.stack[-1].crumbs, a.stack[-1].sel), (None, ["j++", "Security"], 0))
        a = self.go(up + ["x"], start="go:Security")
        self.assertEqual((a.aim, a.buf), (None, "x"))
        a = self.go(up + [curses.KEY_LEFT] * 3 + [curses.KEY_RIGHT] * 9, start="go:Security")
        self.assertEqual((a.aim, a.stack[-1].crumbs), (1, ["j++", "Security"]))

    def test_the_arrows_out_of_everything(self):
        up = [curses.KEY_UP]
        jobs = {"page": lambda ui: ui.page("Waiting", "text"), "list": lambda ui: ui.choose("Waiting", ["one", "two"]), "ask": lambda ui: ui.ask("Which one?"),
                "long": lambda ui: ui.page("Waiting", "text\n" * 90)}
        for name, fn in jobs.items():
            for right, there in ((0, ["j++"]), (1, ["j++", "Security"])):
                a = self.job(fn, up + [curses.KEY_RIGHT] * right + ["\n"])
                self.assertEqual((a.stack[-1].crumbs, a.msg, a.pending, a.aim), (there, "", None, None), name)
        a = self.go("add a person\n", up + ["\n"])
        self.assertEqual((a.stack[-1].crumbs, a.form, a.aim), (["j++"], None, None))
        with mock.patch("curses.raw"), mock.patch("curses.noraw"), mock.patch("curses.cbreak"):
            a = self.go("/usr/share\n", up * 3 + [curses.KEY_RIGHT, "\n"], size=(24, 100))
        self.assertEqual((a.stack[-1].crumbs, a.backdrop, a.aim), (["j++", "Files and storage"], None, None))

    def test_the_line_shows_what_is_chosen(self):
        a = self.go([curses.KEY_UP] * 12 + [curses.KEY_RIGHT], lambda: None, start="go:Security/Security updates")
        a.draw()
        lines = a.scr.lines()
        self.assertRegex(lines[0], "Home . Security . Security updates")
        self.assertIn("go there", lines[-2] + lines[-1] + lines[-3])
        a.aim = None

    def test_a_yes_or_no_keeps_enter(self):
        """On a question before a change, Enter means yes. So the arrows stay out of the line there."""
        a = self.job(lambda ui: self.assertFalse(ui.sure("Go on?", ["now"], 1)), [curses.KEY_UP] * 4, lambda: None, "\x1b")
        self.assertIsNone(a.aim)

    def test_no_name_twice(self):
        a = self.job(lambda ui: ui.page("Security updates", "text"), lambda: None, ("click", "Security updates"))
        self.assertEqual(a.stack[-1].crumbs, UPDATES)           # from the page to the screen with the same name
        a.running = "updates.secwait"
        self.assertEqual(a._crumbs("Security updates"), UPDATES)

    # ---------- where a job lives ----------
    def test_the_address_of_every_job(self):
        a = make()
        for job, (area, screen) in menus.PLACE.items():
            a.stack, a.running = [a.home()], job
            crumbs = a.where()
            self.assertTrue(all(a.is_place(crumbs[:n + 1]) for n in range(len(crumbs))), crumbs)
            self.assertIn(area, crumbs)
            if screen != "More":
                self.assertEqual(crumbs[-1], screen)

    def test_a_job_on_two_screens_stays_where_it_was_opened(self):
        both = {}
        for area, screen, o in spec.every():
            both.setdefault(o["action"], []).append((area["name"], screen))
        for job, places in both.items():
            for area, screen in places if len(places) > 1 else []:
                a = make()
                a.stack, a.running = a.way_to(f"go:{area}/{screen}" if screen != "More" else f"go:{area}"), job
                self.assertEqual(a.where()[:len(a.stack[-1].crumbs)], a.stack[-1].crumbs)

    def test_from_another_window(self):
        a = make()
        a.stack, a.running = a.way_to("go:Network/VPN"), "updates.secwait"
        self.assertEqual(a.where(), UPDATES)

    def test_small_windows_keep_home(self):
        long = ["j++", "Apps and websites", "Websites", "Sites"]
        for rows, cols in SIZES:
            for corners in ("round", "plain"):
                a = make(rows, cols, corners=corners)
                a.stack = a.way_to("go:Websites/Sites")
                a.frame(long + ["All sites (on or off), and a very long name after it"], [[]])
                line = a.scr.lines()[0]
                self.assertRegex(line, "^ *Home ")
                self.assertLessEqual(len(line.rstrip()), cols - 1)
                for x0, x1, to in a.spots:
                    self.assertIn(line[x0 + a.left:x1 + a.left], (to[-1], "Home", theme.S["dots"]))
                self.assertEqual(a.spots[-1][2], long)
        theme.characters("square")


if __name__ == "__main__":
    unittest.main()
