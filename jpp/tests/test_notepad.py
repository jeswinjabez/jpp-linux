"""The window for texts: reading, writing, saving, the mouse, and how logs look in it."""
import os
import tempfile
import unittest
from unittest import mock

from test_mouse import app, code
from jpp import loglines, notepad, theme


class Texts(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.addCleanup(theme.characters, "square")
        self.dir = t.name

    def file(self, text, name="a.txt"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(text.encode() if isinstance(text, str) else text)
        return path

    def saved(self, path):
        return self.bytes(path).decode()

    def bytes(self, path):
        with open(path, "rb") as f:
            return f.read()

    def open(self, path, keys=(), rows=24, cols=80, **more):
        """The window after these keys. What isn't saved then stays unsaved."""
        w = notepad.prepare(app(rows, cols), path, **more)
        w.measure()
        w.show_pointer()
        w.paint()
        if keys:
            w.ui.scr.keys = list(keys)
            with mock.patch.object(w, "may_leave", lambda: True):
                w.run()
            w.ui.painter = None
            w.paint()
        return w

    def spot(self, w, line, col):
        """Where this letter is on the screen."""
        y = next(n for n, (ln, _) in enumerate(w.rows) if ln == line)
        return w.box[0] + y, w.box[1] + col

    # ---------- the text stays as it is ----------
    def test_only_what_was_typed_is_changed_in_the_file(self):
        for text in ("one\ntwo\n", "one\r\ntwo\r\n", "no end", "", "\ttabs \nand trailing  \n\n\n", "gr\u00fc\u00dfe \u20ac \u4e2d\u6587\n", b"latin \xe9\xff\nx\n", "form\x0cfeed\x1b[31m\n"):
            with self.subTest(text=text):
                path = self.file(text)
                before = self.bytes(path)
                w = self.open(path)
                self.assertTrue(w.save() is not False)
                self.assertEqual(self.bytes(path), before)
                w = self.open(path, "X\x13")
                self.assertEqual(self.bytes(path), b"X" + before)

    def test_type_save_undo(self):
        path = self.file("one\n")
        w = self.open(path, "hello \x13")
        self.assertEqual(self.saved(path), "hello one\n")
        self.assertFalse(w.note.changed)
        w = self.open(path, "abc\x1a\x13")
        self.assertEqual(self.saved(path), "hello one\n")
        w = self.open(path, "abc")
        self.assertTrue(w.note.changed)

    def test_arrows_never_delete_and_backspace_does(self):
        path = self.file("one two\n")
        w = self.open(path, ["\x1b", "[", "C"] * 3 + ["\x1b", "[", "D"] * 2 + ["\x13"])
        self.assertEqual(self.saved(path), "one two\n")
        w = self.open(path, ["\x1b", "[", "C"] * 3 + ["\x7f", "\x13"])
        self.assertEqual(self.saved(path), "on two\n")
        self.assertEqual(w.note.at, (0, 2))

    def test_find_and_next(self):
        w = self.open(self.file("a pear\nno\nPEAR again\n"), find="pear")
        self.assertEqual(w.note.at[0], 0)
        w.press("^g")
        self.assertEqual(w.note.at[0], 2)

    # ---------- the mouse ----------
    def test_click_places_the_pointer_and_dragging_selects(self):
        path = self.file("one two three\nfour five\n")
        y, x = self.spot(self.open(path), 0, 4)
        w = self.open(path, code("left", y, x) + ["X"])
        self.assertEqual(w.note.text(), "one Xtwo three\nfour five\n")
        drag = list(f"\x1b[<0;{x + 1};{y + 1}M\x1b[<32;{x + 4};{y + 1}M\x1b[<0;{x + 4};{y + 1}m")
        w = self.open(path, drag + ["\x1b", "[", "3", "~"])
        self.assertEqual(w.note.text(), "one  three\nfour five\n")
        w = self.open(path, drag + ["Y"])
        self.assertEqual(w.note.text(), "one Y three\nfour five\n")

    def test_a_double_click_selects_a_word(self):
        path = self.file("one two three\n")
        y, x = self.spot(self.open(path), 0, 5)
        w = self.open(path, code("left", y, x) + code("left", y, x) + ["\x1b", "[", "3", "~"])      # each click has a press and a release
        self.assertEqual(w.note.text(), "one  three\n")

    def test_right_click_is_like_in_notepad(self):
        path = self.file("one two\n")
        for reading, want in ((False, ["Paste", "Select all", "Find", "Replace", "Save as"]), (True, ["Copy this line", "Select all", "Find", "Refresh", "Save as"])):
            w = self.open(path)
            w.why = "This is for reading." if reading else ""
            w.ui.pointer = self.spot(w, 0, 2)
            with mock.patch.object(w.ui, "popup", return_value=None) as popup:
                w.mouse("right")
            self.assertEqual([r[0] for r in popup.call_args[0][3]], want)
        w = self.open(path)
        w.note.mark, w.note.at = (0, 0), (0, 3)
        w.ui.pointer = self.spot(w, 0, 1)
        with mock.patch.object(w.ui, "popup", return_value=1) as popup:       # Copy
            w.mouse("right")
        self.assertEqual([r[0] for r in popup.call_args[0][3]][:5], ["Cut", "Copy", "Paste", "Delete", "Select all"])
        self.assertEqual(w.note.text(), "one two\n")

    def test_the_wheel_and_the_keys_scroll(self):
        path = self.file("".join(f"line {n}\n" for n in range(300)))
        w = self.open(path)
        self.assertIn("line 0", w.ui.scr.text())
        for _ in range(200):
            w.mouse("down")
        w.paint()
        self.assertIn("line 299", w.ui.scr.text())
        for _ in range(200):
            w.mouse("up")
        w.paint()
        self.assertEqual(w.top, (0, 0))
        for k in ["pgdn"] * 3 + ["down"] * 5:
            w.press(k)
        w.paint()
        self.assertGreater(w.top[0], 20)

    # ---------- how it looks ----------
    def test_long_lines_go_on_below_and_nothing_is_lost(self):
        text = " ".join(f"word{n}" for n in range(200))
        for size in ((24, 80), (30, 100), (42, 124)):
            w = self.open(self.file(text + "\n"), rows=size[0], cols=size[1])
            pieces = w.pieces(0)
            self.assertEqual("".join(text[a:b] for a, b in pieces), text)
            self.assertTrue(all(len(text[a:b].rstrip()) <= w.tw for a, b in pieces))

    def test_how_bad_a_line_is_in_the_ways_programs_write_it(self):
        for line, level, program in (("2026-12-31 09:12:01 INFO shop[812]: started", "", "shop"), ("2026-12-31 09:13:20 WARN shop[812]: that was slow", "warn", "shop"),
                                     ("2026-12-31 09:14:02,123 ERROR Could not: open it", "bad", ""), ("2026-12-31 09:14:02.123  WARN 812 --- [main] o.s.b.Foo : hm", "warn", ""),
                                     ("[2026-12-31 09:14:02] production.ERROR: Class not there", "bad", "production"), ('{"time": "x", "level": "error", "msg": "y"}', "bad", ""),
                                     ("2026-12-31 09:14:02 INFO 0 errors found", "", ""), ("2026-12-31 14:30:05 CET INFO started", "", "")):
            r = loglines.read(line)
            self.assertEqual((r.level, "".join(line[a:b] for a, b, kind, _ in r.spans if kind == "name")), (level, program), line)
            words = [line[a:b] for a, b, kind, _ in r.spans if kind == level]
            self.assertTrue(not level or words, line)
            self.assertNotIn("INFO", "".join(line[a:b] for a, b, kind, _ in r.spans if kind == "time"))

    def test_a_log_opens_at_its_end_and_is_never_changed(self):
        lines = [f"2026-12-31T14:{n // 60:02}:{n % 60:02}+00:00 vm nginx[12]: worker {n} started" for n in range(200)]
        lines[190] = "2026-12-31T14:03:10+00:00 vm nginx[12]: error: can't open the file"
        path = self.file("\n".join(lines) + "\n", "nginx.log")
        w = self.open(path)
        self.assertTrue(w.log)
        self.assertTrue(w.why)
        self.assertIn("worker 199", w.ui.scr.text())
        self.assertEqual(self.saved(path), "\n".join(lines) + "\n")
        w.note.at, w.top = (0, 0), (0, 0)
        w.press("error")
        w.paint()
        self.assertIn("can't open the file", w.ui.scr.text())

    def test_what_is_bad_in_a_log(self):
        for line, level in (("Dec 31 14:30:05 vm sshd[1]: Failed password for root", "bad"), ("Dec 31 14:30:05 vm cron[1]: job done, 0 errors", ""),
                            ("2026/12/31 14:30:05 [error] 12#12: *1 open() failed", "bad"), ("2026/12/31 14:30:05 [warn] 12#12: low", "warn"),
                            ('10.0.0.9 - - [31/Dec/2026:14:30:05 +0000] "GET / HTTP/1.1" 200 5', ""), ('10.0.0.9 - - [31/Dec/2026:14:30:05 +0000] "GET / HTTP/1.1" 502 5', "bad"),
                            ("2026-12-31 14:30:05 3 [Note] mariadbd: ready for connections.", "")):
            with self.subTest(line=line):
                self.assertEqual(loglines.read(line).level, level)

    def test_the_parts_of_a_log_line_never_change_the_line(self):
        for line in ("Dec 31 14:30:05 vm sshd[1]: Failed password", "x" * 5000, "", "\x00\x01", "2026-12-31T14:30:05Z", "[   12.345678] usb 1-1: new device"):
            for a, b, *_ in loglines.read(line).spans:
                self.assertTrue(0 <= a <= b <= len(line))


if __name__ == "__main__":
    unittest.main()
