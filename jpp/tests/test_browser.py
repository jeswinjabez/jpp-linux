"""The Browser without Chromium: what was typed, how a page is drawn, and what a click means. pages/ has websites for the real one."""
import ctypes.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

from test_mouse import app
from jpp import browser, chrome, nss, theme


def look(**more):
    return {"title": "A page", "url": "https://a.b/", "ready": "complete", "words": [], "fields": [], "pictures": [], "inner": [], "labels": [], "rules": [], "at": 0, "high": 300, "left": 0, **more}


def field(**more):
    return {"x": 80, "y": 32, "w": 240, "h": 24, "left": 8, "type": "text", "value": "", "hint": "", "on": False, "at": 0, "off": False, "checked": False, "n": 0, "frame": ("s", "f"), **more}


def text(sheet):
    return ["".join(sheet.cells.get((r, c), (" ", 0))[0] for c in range(sheet.cols)).rstrip() for r in range(sheet.rows)]


def picture(rows, how=0):
    """A PNG file, each row packed in the way how."""
    wide, raw, before = len(rows[0]) * 3, b"", bytes(len(rows[0]) * 3)
    for row in rows:
        line = bytes(v for p in row for v in p)
        out = []
        for i, v in enumerate(line):
            a, b, c = line[i - 3] if i > 2 else 0, before[i], before[i - 3] if i > 2 else 0
            p = a + b - c
            near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            out.append((v - (0, a, b, (a + b) // 2, near)[how]) & 255)
        raw, before = raw + bytes([how]) + bytes(out), line

    def part(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", wide // 3, len(rows), 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")


class Typed(unittest.TestCase):
    def test_an_address_or_words(self):
        for said, url in (("debian.org", "https://debian.org"), ("www.google.com", "https://www.google.com"), ("localhost:8080/a", "http://localhost:8080/a"), ("192.168.1.4", "http://192.168.1.4"),
                          ("http://a.b/c d", browser.SEARCH + "http%3A%2F%2Fa.b%2Fc+d"), ("debian", browser.SEARCH + "debian"), ("how to cook rice?", browser.SEARCH + "how+to+cook+rice%3F"), ("c++ & c#", browser.SEARCH + "c%2B%2B+%26+c%23"),
                          ("what is 1.5", browser.SEARCH + "what+is+1.5"), ("$(id)", browser.SEARCH + "%24%28id%29"), ("-v", browser.SEARCH + "-v")):
            self.assertEqual(browser.meant(said), url, said)

    def test_the_first_page_is_duckduckgo(self):
        self.assertEqual(browser.START, "https://lite.duckduckgo.com/lite/")

    def test_every_usual_error_has_plain_words(self):
        for code in ("ERR_NAME_NOT_RESOLVED", "ERR_INTERNET_DISCONNECTED", "ERR_CONNECTION_REFUSED", "ERR_TIMED_OUT"):
            self.assertNotIn("ERR", browser.WHY[code])


class Pictures(unittest.TestCase):
    def test_png(self):
        rows = [[(10, 20, 30), (200, 100, 0), (255, 255, 255)], [(0, 0, 0), (7, 8, 9), (90, 91, 92)], [(1, 2, 3), (4, 5, 6), (250, 251, 252)]]
        for how in range(5):
            self.assertEqual(chrome.png(picture(rows, how)), rows, how)

    def test_colours(self):
        self.assertEqual([browser.near(c) for c in ((0, 0, 0), (255, 255, 255), (255.0, 0, 0), (95, 95, 95))], [16, 231, 196, 59])


class Drawing(unittest.TestCase):
    def setUp(self):
        self.ui = app(42, 124)

    def test_words_stand_where_the_page_has_them(self):
        sheet = browser.draw(self.ui, look(words=[[8, 24, 40, "Hello", "t"], [56, 24, 32, "link", "l"], [8, 56, 32, "Send", "b"]]), [], 60, 10)
        self.assertEqual(text(sheet)[:4], ["", " Hello link", "", " Send"])
        self.assertEqual(sheet.places[1, 7], (60, 24))
        self.assertEqual(sheet.cells[1, 7][1], self.ui.at("orange"))

    def test_lines_never_cover_each_other(self):
        """Two columns whose lines are 5 dots apart, like an encyclopedia with a table at the right."""
        words = [[8, 20 + 16 * n, 160, f"left {n} " + "x" * 12, "t"] for n in range(8)] + [[400, 25 + 16 * n, 56, f"right {n}", "t"] for n in range(8)]
        found = text(browser.draw(self.ui, look(words=words), [], 100, 12))
        for n in range(8):
            self.assertTrue(any(f"left {n} xxxxxxxxxxxx" in ln for ln in found), found)
            self.assertTrue(any(f"right {n}" in ln for ln in found), found)

    def test_a_number_and_its_title_share_a_row(self):
        found = text(browser.draw(self.ui, look(words=[[8, 30, 16, "5.", "t"], [40, 34, 40, "Title", "l"], [40, 50, 40, "Below", "t"]]), [], 60, 8))
        self.assertIn(" 5.  Title", found)

    def test_what_is_typed_is_dark_on_light(self):
        """Whatever colours the website wants."""
        ui = self.ui
        for more in ({"value": "debian linux"}, {"hint": "Search"}, {"value": "one\ntwo", "type": "textarea", "h": 64}, {"value": "Small", "type": "select"}):
            sheet = browser.draw(ui, look(fields=[field(**more)]), [], 60, 10)
            tones = {t for (r, c), (ch, t) in sheet.cells.items() if ch.strip()}
            self.assertLessEqual(tones, {ui.at("ink", "paper"), ui.at("ink_soft", "paper")}, more)
        self.assertGreater(theme.FULL["paper"] - theme.FULL["ink"], 15)

    def test_the_cursor_stands_where_somebody_types(self):
        for value, at, col in (("", 0, 11), ("abc", 3, 14), ("abc", 1, 12), ("x" * 100, 100, 38)):
            sheet = browser.draw(self.ui, look(fields=[field(on=True, value=value, at=at)]), [], 60, 10)
            self.assertEqual(sheet.cursor, (2, col), (value, at))
        sheet = browser.draw(self.ui, look(fields=[field(on=True, type="textarea", h=64, value="ab\ncdef", at=5)]), [], 60, 10)
        self.assertEqual(sheet.cursor, (3, 13))

    def test_boxes_to_tick(self):
        found = text(browser.draw(self.ui, look(fields=[field(type="checkbox", w=24, h=16, checked=True), field(type="radio", w=24, h=16, y=64)]), [], 60, 10))
        self.assertIn("          [x]", found)
        self.assertIn("          ( )", found)

    def test_a_button_with_only_a_picture_says_what_it_is(self):
        found = text(browser.draw(self.ui, look(words=[[8, 24, 40, "Hello", "t"], [120, 24, 40, "World", "t"]], labels=[[56, 24, 24, "Search by picture", "b", 0], [8, 56, 24, "Menu", "b", 0]]), [], 60, 10))
        self.assertEqual(found[1], " Hello Search… World".replace("…", theme.S["dots"]) if theme.UTF8 else found[1])
        self.assertEqual(found[3], " Menu")

    def test_names_of_buttons_side_by_side_are_whole_when_there_is_room(self):
        sheet = browser.draw(self.ui, look(words=[[8, 24, 40, "Menu", "t"], [320, 24, 48, "Donate", "t"]], labels=[[240, 24, 32, "Search", "b", 0], [280, 24, 32, "Appearance", "b", 0]]), [], 60, 10)
        self.assertEqual(text(sheet)[1], " Menu" + " " * 17 + "Search Appearance Donate")
        self.assertEqual({sheet.places[1, c] for c in range(22, 28)}, {(256.0, 24)})          # every letter is the button
        self.assertEqual({sheet.places[1, c] for c in range(29, 39)}, {(296.0, 24)})

    def test_letters_that_need_two_places(self):
        sheet = browser.draw(self.ui, look(words=[[8, 24, 64, "中文ab", "t"]]), [], 60, 10)
        self.assertEqual(text(sheet)[1], " 中文ab")
        self.assertEqual(sheet.cells[1, 2], ("", sheet.cells[1, 1][1]))

    def test_nothing_strange_reaches_the_terminal(self):
        sheet = browser.draw(self.ui, look(words=[[8, 24, 64, "a\x1b[31mb\u202ec\ue001d\ud800e", "t"]]), [], 60, 10)
        self.assertEqual(text(sheet)[1].strip(), "a[31mbcde")

    def test_it_never_leaves_its_window(self):
        sheet = browser.draw(self.ui, look(words=[[460, 24, 200, "a long word at the edge", "t"], [-40, 40, 200, "begins outside", "t"], [8, 9999, 20, "far", "t"]], fields=[field(x=400, w=900), field(x=-50, y=100)],
                                           pictures=[[-10, -10, 5000, 5000, ""]], rules=[[0, 50, 9000]], labels=[[470, 70, 20, "Menu", "b", 0]]), [[(200, 10, 10)] * 120] * 40, 60, 10)
        self.assertTrue(all(0 <= r < 10 and 0 <= c < 60 for r, c in sheet.cells))


class Press(unittest.TestCase):
    """The keys and the mouse. The page is a mock."""
    def setUp(self):
        self.ui = app(42, 124)
        engine = mock.Mock(_talk=None, gone=False, folder=None, home="/nowhere", uid=0, gid=0)
        self.w = browser.Window(self.ui, engine)
        self.page = mock.Mock(KEYS=chrome.Page.KEYS, loading=False, stale=False)
        self.w.pages, self.w.cols, self.w.rows, self.w.look = [self.page], 122, 30, look()
        self.w.sheet = browser.draw(self.ui, self.w.look, [], 122, 30)

    def test_typing_an_address(self):
        for k in "debian.org":
            self.w.press(k)
        self.assertEqual(self.w.buf, "debian.org")
        self.w.press("enter")
        self.page.go.assert_called_with("https://debian.org")

    def test_typing_in_the_page(self):
        self.w.look = look(fields=[field(on=True)])
        for k in ("a", " ", "backspace", "enter"):
            self.w.press(k)
        self.assertEqual([c[0][0] for c in self.page.text.call_args_list], ["a", " "])
        self.assertEqual([c[0][0] for c in self.page.key.call_args_list], ["backspace", "enter"])
        self.assertEqual(self.w.buf, "")
        self.w.mouse(33, 20, "click")                       # the box at the bottom: now an address
        self.w.press("x")
        self.assertEqual(self.w.buf, "x")
        self.assertFalse(self.w.press("esc"))               # first only the box
        self.assertEqual(self.w.buf, "")
        self.assertFalse(self.w.here)
        self.assertTrue(self.w.press("esc"))

    def test_back_goes_through_the_pages_and_then_out(self):
        self.page.steps.return_value = True
        self.assertFalse(self.w.press("go-back"))
        self.page.steps.return_value = False
        new = mock.Mock(loading=False)
        new.steps.return_value = False
        self.w.pages.append(new)
        self.assertFalse(self.w.press("go-back"))           # a window that the page opened
        new.close.assert_called()
        self.assertTrue(self.w.press("go-back"))

    def test_close(self):
        for k in ("close", "esc", "^c", "place"):
            self.assertTrue(self.w.press(k), k)

    def test_a_click_goes_to_the_page_at_its_place(self):
        self.w.look = look(words=[[83, 27, 40, "Hello", "l"]])
        self.w.sheet = browser.draw(self.ui, self.w.look, [], 122, 30)
        self.w.mouse(1, 12, "click")
        x, y, count = self.page.click.call_args[0]
        self.assertTrue(83 <= x < 123 and y == 27 and count == 1, (x, y, count))

    def test_a_certificate_that_is_wrong_is_asked_about(self):
        self.w.asked = "https://router.lan/"
        for yes in (False, True):
            with mock.patch.object(self.ui, "sure", return_value=yes) as sure:
                self.w.opened("net::ERR_CERT_AUTHORITY_INVALID")
            self.assertIn("router.lan", sure.call_args[0][0])
            self.assertEqual(self.w.engine.ask.called, yes)

    def test_an_address_without_https_tries_http_once(self):
        self.w.asked, self.w.typed_plain = "https://printer.home/", True
        self.w.opened("net::ERR_CONNECTION_REFUSED")
        self.page.go.assert_called_with("http://printer.home/")
        self.w.opened("net::ERR_CONNECTION_REFUSED")
        self.assertEqual(self.page.go.call_count, 1)
        self.assertTrue(self.w.bad)


class Trusted(unittest.TestCase):
    """Chromium doesn't know what this server was told to trust, like the authority of a company. j++ tells it."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def file(self, name, *ones):
        path = os.path.join(self.folder, name)
        with open(path, "w") as f:
            f.write("".join(f"# a name\n-----BEGIN CERTIFICATE-----\n{one}\n-----END CERTIFICATE-----\n" for one in ones))
        return path

    def test_only_the_ones_that_somebody_added(self):
        self.file("debian-a.crt", "AAAA\nBBBB")
        self.file("debian-b.crt", "CCCC")
        everything = self.file("all", "AAAA\nBBBB", "CCCC", "MINE\nMINE", "MINE\nMINE")
        self.assertEqual(nss.own(everything, self.folder + "/*.crt"), ["MINEMINE"])

    def test_nothing_when_the_server_has_no_list(self):
        self.assertEqual(nss.own(self.folder + "/none", self.folder + "/*.crt"), [])
        self.assertEqual(nss.own(self.file("all", "AAAA"), self.folder + "/*.crt"), [])          # then nobody can say what was added

    @unittest.skipUnless(shutil.which("openssl") and ctypes.util.find_library("nss3"), "needs the library of Chromium")
    def test_the_database_that_chromium_reads(self):
        key, crt = self.folder + "/k", self.folder + "/c"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", key, "-out", crt, "-subj", "/CN=Our company"], check=True, capture_output=True)
        out = subprocess.run([sys.executable, "-I", nss.__file__, self.folder + "/db"], input="\n".join([*nss.read(crt), "no certificate"]), capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "1", out.stderr)
        self.assertEqual(sorted(os.listdir(self.folder + "/db")), ["cert9.db", "key4.db", "pkcs11.txt"])


class Engine(unittest.TestCase):
    def test_it_never_runs_as_root_and_never_without_its_sandbox(self):
        with mock.patch("jpp.mine.UID", 0):
            self.assertEqual(chrome.whose(), (None, chrome.NOBODY, chrome.NOBODY))
        with mock.patch("jpp.mine.UID", 1000), mock.patch("jpp.mine.GID", 1000), mock.patch("jpp.mine.HOME", "/home/anita"):
            self.assertEqual(chrome.whose(), ("/home/anita", 1000, 1000))
        for name in ("chrome.py", "browser.py"):
            with open(os.path.join(os.path.dirname(chrome.__file__), name)) as f:
                code = f.read()
            self.assertNotIn("no-sandbox", code)
            self.assertNotIn("remote-debugging-port", code)

    def test_the_style_is_valid_in_the_script(self):
        self.assertIn(json.dumps(chrome.STYLE), chrome.DRESS)


if __name__ == "__main__":
    unittest.main()
