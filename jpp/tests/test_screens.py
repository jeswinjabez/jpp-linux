"""Draws every screen at many window sizes, without a terminal."""
import curses
import re
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import app, live, spec, theme
from jpp.ui import Item, Screen, Ui, shorten


class Paper:
    """Remembers what is drawn, and complains when something is drawn outside the window or over other text."""

    def __init__(self, rows, cols, keys=()):
        self.size, self.keys, self.cells = (rows, cols), list(keys), {}

    def getmaxyx(self):
        return self.size

    def erase(self):
        self.cells = {}

    def addstr(self, y, x, text, attr=0):
        for n, ch in enumerate(text):
            if not (0 <= y < self.size[0] and 0 <= x + n < self.size[1]):
                raise AssertionError(f"outside the window: {text!r} at {y},{x}")
            if self.cells.get((y, x + n), " ") != " ":
                raise AssertionError(f"{text!r} is drawn over other text at {y},{x + n}")
            self.cells[y, x + n] = ch

    def get_wch(self):
        if not self.keys:
            raise curses.error("no input")
        return self.keys.pop(0)

    def lines(self):
        return ["".join(self.cells.get((y, x), " ") for x in range(self.size[1])).rstrip() for y in range(self.size[0])]

    def text(self):
        return "\n".join(self.lines())

    def __getattr__(self, name):
        return lambda *a, **k: None


COUNTS = {n: live.Count("1 running", "nginx running \u00b7 1 site, 1 on", card=["1 site running"]) for n in spec.BY_NAME}
GOOD = (True, [], 41, 12)
BAD = (False, [{"kind": "service", "name": "nginx", "text": "nginx stopped"}], 97, 12)
EMPTY_BOX = r"[\u2502|] (?:\S{2}|>) +[\u2502|]"         # the search picture, or the sign of the home screen, and nothing typed
SIZES = [(24, 80), (18, 50), (18, 60), (20, 72), (24, 76), (30, 100), (36, 120), (45, 160), (60, 240), (24, 132)]


def make(rows=24, cols=80, keys=(), health=GOOD, corners="round"):
    with mock.patch.object(app.App, "setup_curses", lambda self: None), \
            mock.patch.object(live.Live, "start", lambda self: None), \
            mock.patch.object(app, "load_settings", dict):
        a = app.App(Paper(rows, cols, keys))
    theme.characters(corners)
    a.live.counts = COUNTS
    a.now = mock.Mock(get=lambda key: (["As it is"], ""))          # the values in Settings, without looking at this computer
    a.health = lambda force=False: health
    return a


class Drawing(unittest.TestCase):
    def tearDown(self):
        theme.characters("square")

    def screens(self, a):
        yield a.home()
        for area in spec.AREAS:
            scr = a.area_screen(area)
            yield scr
            for sub in area["subs"]:
                scr = a.sub_screen(area, sub)
                yield scr
                if sub["more"]:
                    yield a.more_screen(scr, sub["more"])

    def test_every_screen_fits_every_window(self):
        for rows, cols in SIZES:
            for corners in ("round", "plain"):
                for health in (GOOD, BAD):
                    a = make(rows, cols, health=health, corners=corners)
                    for scr in self.screens(a):
                        a.stack = [a.home(), scr]
                        for sel in (0, 1, len(scr.items) - 1):
                            scr.sel = min(sel, len(scr.items) - 1)
                            with self.subTest(size=(rows, cols), screen=scr.crumbs, sel=sel, corners=corners):
                                a.draw()
                                text = a.scr.text()
                                self.assertIn("Home", text)
                                self.assertRegex(text, EMPTY_BOX)
                                if scr.sel:                     # the chosen card is on the screen
                                    self.assertIn(scr.sel, a.regions)

    def test_moving_around_changes_no_text(self):
        """Nothing pops up under the cards: whatever card is chosen, the screen says the same."""
        for rows, cols in ((24, 80), (30, 100), (45, 160)):
            a = make(rows, cols)
            for scr in self.screens(a):
                a.stack = [a.home()] + [scr] * (len(scr.crumbs) > 1)
                seen = {}
                for sel in range(len(scr.items)):
                    a.stack[-1].sel, a.stack[-1].scroll = sel, 0
                    a.draw()
                    if not a.stack[-1].scroll:
                        seen.setdefault(re.sub(r"\d\d:\d\d:\d\d|:\d\d\b|up \d+ \w+ *|(CPU|Memory|Disk) \S+ *\d+% *", "", a.scr.text()), sel)         # the clock may go on meanwhile
                with self.subTest(size=(rows, cols), screen=scr.crumbs):
                    self.assertEqual(len(seen), 1, "\n".join(seen))
                    text = "".join(seen)
                    self.assertNotIn("Enter opens", text)
                    self.assertNotIn("all actions", text)
                    self.assertRegex(text, EMPTY_BOX)             # and nothing stands in the search box

    def test_putty_default_size(self):
        a = make(24, 80)
        a.draw()
        text = a.scr.text()
        for word in ["CPU", "MEM", "DISK", "USERS", "STOP", "FREE", "PORTS", "FIREWALL", "ONLINE", "FAVORITES", "linux", "quit"]:
            self.assertIn(word, text)
        self.assertNotIn("good", text)                                     # nothing is wrong, so nothing is said about it
        self.assertEqual(text.count("\u256d"), len(spec.BOXES) + 2)       # the boxes, Favorites and the search box
        for area in spec.AREAS:                            # no scrolling needed, and Esc and L are on the key bar
            a.stack = [a.home(), a.area_screen(area)]
            a.draw()
            self.assertEqual(len(a.regions), len(a.stack[-1].items), area["name"])
            self.assertEqual(a.scr.text().count("\u2570"), len(a.stack[-1].items) + 1, area["name"])     # every card is whole
            last = a.scr.lines()[-1]
            self.assertIn("Esc", last)
            self.assertIn(" L ", last)

    def test_the_search_box_stands_right_above_the_keys(self):
        for rows, cols in SIZES:
            a = make(rows, cols)
            for scr in self.screens(a):
                a.stack = [a.home()] + [scr] * (len(scr.crumbs) > 1)
                a.draw()
                free = len(scr.crumbs) == 1 and rows >= 38          # the home screen has a free row above the keys, as in the picture
                self.assertRegex(a.scr.lines()[-3 - free], "^ *" + EMPTY_BOX, (rows, cols, scr.crumbs))

    def test_the_dot_is_green_when_all_is_well_and_red_for_an_alert(self):
        for size in ((24, 80), (20, 60)):
            tones = []
            for health in (GOOD, BAD):
                a = make(*size, health=health)
                a.at = lambda fg="text", bg="base", bold=False: fg
                rows = a.status_rows("health", size[1] - 2, bars=size[0] > 22)
                tones.append([tone for row in rows for text, tone in row if theme.S["on"] in text])
            self.assertEqual(tones, [["green"], ["red"]], size)

    def test_pitch_black(self):
        """Number 16 is #000000. What is chosen still stands out."""
        self.assertEqual((theme.FULL["base"], theme.FULL["panel"]), (16, 16))
        self.assertNotEqual(theme.FULL["lift"], 16)

    def test_red_starts_above_80_percent(self):
        for percent, tone in ((80, "orange"), (81, "red"), (100, "red")):
            a = make()
            a.at = lambda fg="text", bg="base", bold=False: fg
            a.meters = lambda: [("CPU", percent)]
            self.assertIn(tone, [t for text, t in a.bars(76) if theme.S["full_dot"] in text])

    def test_esc_on_the_home_screen_says_nothing(self):
        a = make()
        a.go_back()
        self.assertEqual((a.msg, len(a.stack)), ("", 1))

    def test_long_messages_and_names(self):
        for rows, cols in SIZES:
            a = make(rows, cols)
            a.stack.append(Screen(["j++", "What's wrong?", "x" * 90], "Pick a fix. Nothing changes before you say yes.", [
                Item(1, "word " * 30, "cause " * 60, "call"), Item(2, "y" * 200, "", "call")],
                status=[("A mistake " * 20, "bad"), ("because " * 40, "plain")], note="note " * 40))
            a.say("Something went wrong " * 30, bad=True)
            self.assertIn("details", a.scr.text())

    def test_plain_characters_only(self):
        a = make(corners="plain")
        for scr in self.screens(a):
            a.stack = [a.home(), scr]
            a.draw()
            self.assertTrue(a.scr.text().isascii(), scr.crumbs)

    def test_only_characters_that_puttys_font_has(self):
        usual = set("\u2584\u25cb\u2022\u02d9\u25a0\u25ac\u2261\u25c4\u25b2\u25bc\u250c\u2510\u2514\u2518\u2500\u2502\u2588\u2591\u25cf\u25ba\u203a\u00b7\u2026\u2020\u2021\u263c"
                    "\u2190\u2191\u2192\u2193\u2019")
        a = make(corners="square")
        for scr in self.screens(a):
            a.stack = [a.home(), scr]
            a.draw()
            odd = {ch for ch in a.scr.text() if not ch.isascii()} - usual
            self.assertEqual(odd, set(), scr.crumbs)

    def test_lists_pages_and_questions(self):
        for rows, cols in SIZES:
            a = make(rows, cols, keys="\x1b")
            self.assertIsNone(a.choose("Pick " * 30, [f"service{n}    active    text {'z' * 200}" for n in range(200)]))
            a.scr.keys = ["\x1b"]
            a.page("Log", "word " * 900 + "\n" + "q" * 1000 + "\nError: failed\n## Title\n$ ls", command="cat " + "x" * 300)
            a.scr.keys = ["n"]
            self.assertFalse(a.confirm("Stop nginx " * 20, ["This runs: sudo " + "x" * 300, "", "+new", "-old"] * 20, 1))
            a.scr.keys = ["\x1b"]
            self.assertFalse(a.confirm("Delete", ["All of it"], 2, "shop"))
            a.scr.keys = ["y"]
            self.assertTrue(a.confirm("Stop", ["x"], 1))

    def test_shorten(self):
        self.assertEqual(shorten("short", 10), "short")
        self.assertEqual(shorten("All services \u00b7 Restart \u00b7 Failed", 24), "All services \u00b7 Restart\u2026")
        self.assertLessEqual(len(shorten("x" * 50, 12)), 12)


class Keys(unittest.TestCase):
    def key(self, typed):
        ui = Ui(Paper(24, 80, typed))
        return ui.getkey(), ui

    def test_what_putty_sends(self):
        for typed, name in [("\x1b[1~", "home"), ("\x1b[4~", "end"), ("\x1b[11~", "f1"), ("\x1b[5~", "pgup"), ("\x1bOA", "up"),
                            ("\x1b[B", "down"), ("\x1bOq", "1"), ("\x1bOx", "8"), ("\x1bOM", "enter"), ("\x1b", "esc"),
                            ("\r", "enter"), ("\x7f", "backspace"), ("a", "a"), ("\x03", "^c"), ("\x1b[Z", "btab")]:
            key, ui = self.key(typed)
            self.assertEqual((key, ui.scr.keys), (name, []), repr(typed))

    def test_unknown_codes_never_become_text(self):
        for typed in ["\x1b[?6c", "\x1b[>0;136;0c", "\x1b[24~", "\x1b[1;7D", "\x1b[[E", "\x1bx"]:
            key, ui = self.key(typed)
            self.assertEqual((key, ui.scr.keys), ("", []), repr(typed))

    def test_mouse_codes(self):
        for typed, where in [("\x1b[<0;12;5M", (4, 11, "click")), ("\x1b[M ,%", (4, 11, "click")),
                             ("\x1b[<64;3;3M", (2, 2, "up")), ("\x1b[<65;3;3M", (2, 2, "down"))]:
            key, ui = self.key(typed)
            self.assertEqual((key, ui.getclick()), ("mouse", where), repr(typed))
        self.assertEqual(self.key("\x1b[<0;12;5m")[0], "")             # letting go is not another click

    def test_arrows_go_where_they_point(self):
        a = make()
        a.draw()
        a.move("right")                                     # the first key only shows where they are
        self.assertEqual((a.stack[-1].sel, a.stack[-1].marked), (1, True))
        for key, sel in [("right", 2), ("down", 6), ("left", 5), ("up", 1), ("left", 1), ("up", 0), ("down", 1)]:
            a.move(key)
            self.assertEqual(a.stack[-1].sel, sel, key)


    def test_the_box_is_empty_in_lists_and_pages(self):
        a = make()
        a.stack = [a.home(), a.area_screen(spec.BY_NAME["Containers"])]
        for show in (lambda: a.choose("Apps", ["one", "two"]), lambda: a.page("Logs", "one\ntwo")):
            a.scr.keys = ["\x1b"]
            with mock.patch.object(a.scr, "get_wch", side_effect=["\x1b", curses.error("nothing more")]):
                show()
            self.assertRegex(a.scr.text(), EMPTY_BOX)


class Terminals(unittest.TestCase):
    def test_answers(self):
        t = theme.read_answers("\x1b[>0;136;0c\x1b[1;2R\x1b[?6c")
        self.assertEqual((t.kind, t.utf8, t.typed), ("putty", True, ""))
        t = theme.read_answers("\x1b[>0;136;0c\x1b[24;3R\x1b[?6c")
        self.assertEqual((t.kind, t.utf8), ("putty", False))
        t = theme.read_answers("8\x1b[>41;379;0c\x1b[1;2R\x1b[?64;1;2c")
        self.assertEqual((t.kind, t.utf8, t.typed), ("other", True, "8"))
        self.assertEqual(theme.read_answers("").kind, "other")

    def test_letters_and_slash(self):
        a = make()
        done = []
        a.linux_shell = lambda: done.append("L")
        a.run_action = lambda name, target=None: done.append(name)
        a.search = lambda words=None: done.append(("search", words))
        a.run_linux = lambda line: done.append(("run", line))
        a.all_actions = lambda: done.append("A")
        for line in ["L", "U", "A", "l", "u", "a", "/", "/logs", "/usr/bin/id"]:
            a.handle_text(line)
        with self.assertRaises(SystemExit):
            a.handle_text("Q")
        self.assertEqual(done, ["L", "history.undo", "A", "L", "history.undo", "A", ("search", None), ("search", "logs"), ("run", "/usr/bin/id")])

    def test_no_example_searches(self):
        """No screen tells people what they could type."""
        for rows, cols in ((24, 80), (45, 160)):
            a = make(rows, cols)
            for scr in Drawing.screens(None, a):
                a.stack = [a.home(), scr]
                for scr.sel in range(len(scr.items)):
                    a.draw()
                    self.assertNotRegex(a.scr.text(), r"Try  |try \"|also type|for example")

    def test_good_news_is_not_red(self):
        from jpp.ui import GOOD_NEWS
        for line in ("No services have failed.", "Nothing failed.", "0 errors"):
            self.assertTrue(GOOD_NEWS.match(line), line)
        for line in ("No space left on device, write failed", "no such file: error", "nginx failed", "No route to host, failed"):
            self.assertFalse(GOOD_NEWS.match(line), line)


if __name__ == "__main__":
    unittest.main()
