"""Folders as small boxes: files, the Trash, logs, finds, and every other place where files are chosen."""
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from test_mouse import app, code, find
from jpp import files, folders, places, spec, theme
from jpp.app import App


def spots(window):
    """{name: where a click on its box goes}, for the boxes that are on the screen."""
    ui, found = window.ui, {}
    top, view = window.draw(window.tiles)
    for i, t in enumerate(window.tiles):
        band, col = window.box.at(i)
        row = top + window.box.starts[band] - window.scroll + 1
        if top <= row < top + view:
            found[t.name] = row, ui.left + sum(window.box.widths[:col]) + col + 3
    return found


class Sandbox(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(theme.characters, "square")
        self.dir = os.path.realpath(t.name)
        for where, name in ((places.files, "TRASH"),):
            self.addCleanup(setattr, where, name, getattr(where, name))
        files.TRASH = os.path.join(self.dir, "trash")
        self.here = os.path.join(self.dir, "here")
        os.mkdir(self.here)

    def make(self, *names):
        for name in names:
            path = os.path.join(self.here, name)
            if name.endswith("/"):
                os.makedirs(path)
            else:
                with open(path, "w") as f:
                    f.write("hello\n" * (1 + len(name)))

    def window(self, keys=(), src=None, rows=24, cols=80, **settings):
        a = app(rows, cols, keys)
        a.ctrl_click = "ctrl"
        a.settings.update(settings)
        w = folders.Window(a, src or places.Folder(self.here))
        w.look()
        return w

    def after(self, *parts, **more):
        """The window after these clicks and keys. A name is a click on its box."""
        at = spots(self.window(**more))
        keys = []
        for p in parts:
            how, name = p if isinstance(p, tuple) else ("key", p)
            if how == "key":
                keys += list(name)
            elif how == "ctrl":
                y, x = at[name]
                keys += list(f"\x1b[<16;{x + 1};{y + 1}M")
            else:
                keys += code(how, *at[name])
        w = self.window(keys, **more)
        w.ui.scr.escs = 0
        w.result = w.run()
        return w


class Boxes(Sandbox):
    def test_real_names_sizes_and_no_box_cut_in_two(self):
        self.make(".cache/", "01/", "very long name of a file that nobody can remember.tar.gz", *(f"note {n}.txt" for n in range(30)))
        for size in ((24, 80), (30, 100), (24, 124), (42, 124), (50, 200), (18, 60)):
            with self.subTest(size=size):
                w = self.window(rows=size[0], cols=size[1])
                for k in (None, *["down"] * 40, "home", *["pgdn"] * 9, *["pgup"] * 9, "end"):
                    if k:
                        w.press(k, w.tiles, None, 5)
                    top, view = w.draw(w.tiles)
                    lines = w.ui.scr.lines()[top:top + view]
                    self.assertTrue(any(i == w.sel for i in range(len(w.tiles)) if top <= top + w.box.rows_of(i)[0] - w.scroll and w.box.rows_of(i)[1] - w.scroll < view), (k, w.ui.scr.text()))
                    self.assertEqual("".join(lines).count("\u250c"), "".join(lines).count("\u2514"), w.ui.scr.text())
        w = self.window(rows=30, cols=100)
        w.draw(w.tiles)
        text = w.ui.scr.text()
        for part in (".cache", "01", "note 1.txt", "42 bytes" if "42 bytes" in text else "66 bytes", "Back", "Select several", "Delete", "New"):
            self.assertIn(part, text)
        self.assertNotIn("one folder up", text)

    def test_one_click_chooses_and_a_double_click_opens(self):
        self.make("shop/", "a.txt")
        w = self.after(("left", "a.txt"))
        self.assertEqual((w.src.path, w.tiles[w.sel].name), (self.here, "a.txt"))
        with mock.patch.object(folders.Window, "go", autospec=True) as go:
            self.after(("left", "shop"), ("left", "shop"))
        self.assertEqual(go.call_args[0][1].path, os.path.join(self.here, "shop"))
        with mock.patch.object(places.files, "view") as view:
            self.after(("left", "a.txt"), ("left", "a.txt"))
        self.assertEqual(view.call_args[0][1], os.path.join(self.here, "a.txt"))
        with mock.patch.object(places.files, "view") as view:       # two boxes, so no double click
            self.after(("left", "a.txt"), ("left", "shop"))
        view.assert_not_called()

    def test_back_goes_one_folder_up_and_stands_on_the_folder_it_left(self):
        self.make("shop/")
        w = self.window(src=places.Folder(os.path.join(self.here, "shop")))
        w.press("^b", w.tiles, None, 5)
        w.look()
        self.assertEqual((w.src.path, w.land), (self.here, "shop"))

    def test_ctrl_click_takes_several_and_delete_takes_them_all(self):
        self.make("a.txt", "b.txt", "c.txt", "d/")
        with mock.patch.object(places.files, "trash_many") as trash:
            w = self.after(("left", "a.txt"), ("ctrl", "c.txt"), ("ctrl", "d"), "\x1b[3~")
        self.assertEqual(sorted(trash.call_args[0][1]), [os.path.join(self.here, n) for n in ("a.txt", "c.txt", "d")])
        self.assertEqual(w.ui.msg, "")

    def test_the_button_select_several_makes_clicks_choose(self):
        self.make("a.txt", "b.txt", "c.txt")
        w = self.window()
        at = spots(w)
        y, x = find(w.ui, "Select several")
        with mock.patch.object(places.files, "trash_many") as trash:
            w = self.window(code("left", y, x + 2) + code("left", *at["a.txt"]) + code("left", *at["b.txt"]) + list("\x1b[3~"))
            w.run()
        self.assertEqual(sorted(os.path.basename(p) for p in trash.call_args[0][1]), ["a.txt", "b.txt"])

    def test_right_click_next_to_the_boxes_is_about_the_folder(self):
        self.make("a.txt")
        for where, kind in ((None, "here"), ("a.txt", "file")):
            w = self.window()
            at = spots(w)
            y, x = at[where] if where else (at["a.txt"][0] + 4, 60)
            w = self.window(code("right", y, x))
            seen = []
            w.ui.context = lambda thing, *a, **k: seen.append(thing.kind)
            w.run()
            self.assertEqual(seen, [kind])

    def test_the_classic_view_is_one_line_for_each_file(self):
        self.make("a.txt", "shop/")
        w = self.window(folders="classic")
        w.draw(w.tiles)
        lines = [ln for ln in w.ui.scr.lines() if "a.txt" in ln or "shop/" in ln or "one folder up" in ln]
        self.assertEqual(len(lines), 3)

    def test_the_wheel_moves_the_page_and_reaches_the_end(self):
        self.make(*(f"f{n:03}" for n in range(200)))
        for view in ("boxes", "classic"):
            w = self.window(folders=view)
            w.draw(w.tiles)
            seen = []
            for _ in range(300):
                w.mouse(w.tiles, 0, 0, "down", 0, False)
                w.draw(w.tiles)
                seen.append(w.scroll)
            self.assertEqual(seen, sorted(seen))
            self.assertGreater(seen[0], 0, "the first turn of the wheel must already move the page")
            self.assertIn("f199", w.ui.scr.text())
            for _ in range(300):
                w.mouse(w.tiles, 0, 0, "up", 0, False)
                w.draw(w.tiles)
            self.assertEqual(w.scroll, 0)
            self.assertIn("f000", w.ui.scr.text())

    def test_typing_shows_only_what_fits(self):
        self.make("apple.txt", "pear.txt")
        w = self.window()
        for k in "pea":
            w.press(k, w.tiles, None, 5)
        self.assertEqual([t.name for t in w.tiles], ["pear.txt"])

    def test_a_job_leaves_the_folder_where_it_is(self):
        self.make(*(f"f{n:03}" for n in range(200)))
        w = self.window()
        w.draw(w.tiles)
        w.press("end", w.tiles, None, 5)
        w.draw(w.tiles)
        before = w.ui.scr.lines()
        w.ui.draw()                                         # what a message or a question draws
        self.assertEqual([ln for ln in w.ui.scr.lines() if "f1" in ln], [ln for ln in before if "f1" in ln])
        self.assertIn("Select several", w.ui.scr.text())
        self.assertNotIn("1-9 open", w.ui.scr.text())

    def test_a_folder_that_is_gone_says_so(self):
        self.make("shop/")
        w = self.window()
        w.go(places.Folder(os.path.join(self.here, "nowhere")))
        self.assertTrue(w.look())
        self.assertEqual(w.src.path, self.here)
        self.assertIn("Couldn't open", w.ui.msg)

    def test_linux_in_the_folder_that_is_open(self):
        """L opens the shell there, ./hello.sh runs, and everything else that is typed means the same as before."""
        self.make("hello.sh", "my script.sh", "Latest.txt", "windows.json", "plain.sh")
        for name, text in (("hello.sh", "#!/bin/sh\n"), ("my script.sh", "#!/bin/sh\n"), ("windows.json", "{}"), ("plain.sh", "#!/bin/sh\n")):
            with open(os.path.join(self.here, name), "w") as f:
                f.write(text)
            os.chmod(os.path.join(self.here, name), 0o644 if name == "plain.sh" else 0o755)
        for typed, want in (("L", "shell"), ("./hello.sh", "./hello.sh"), ("./my\\ script.sh", "./my\\ script.sh"), ("./windows.json", None), ("./plain.sh", None), ("./gone.sh", None)):
            did = []
            with mock.patch.object(App, "linux_shell", lambda ui: did.append(("shell", os.getcwd()))), \
                    mock.patch.object(App, "run_linux", lambda ui, line: did.append((line, os.getcwd()))):
                self.after(*typed, "\n")
            self.assertEqual(did, [(want, self.here)] if want else [], typed)

    def test_picking_a_file_or_a_folder(self):
        self.make("a.txt", "shop/")
        w = self.after(("left", "a.txt"), ("left", "a.txt"), src=places.Folder(self.here, "file"))
        self.assertEqual(w.result, os.path.join(self.here, "a.txt"))
        w = self.after(("left", "Use this folder"), ("left", "Use this folder"), src=places.Folder(self.here, "folder"))
        self.assertEqual(w.result, self.here)


class Places(Sandbox):
    def test_size_and_date_as_much_as_fits(self):
        at = time.mktime((time.localtime().tm_year, 12, 31, 16, 33, 0, 0, 0, -1))
        both, day, size = folders.Tile("a", "text", 2, at), folders.Tile("a", "text", None, at), folders.Tile("a", "text", 2)
        for tile, room, text in ((both, 22, "2 bytes   31 Dec 16:33"), (both, 21, "2 bytes  31 Dec 16:33"), (both, 20, "2 bytes   31 Dec"), (both, 15, "2 bytes  31 Dec"), (both, 9, "2 bytes"),
                                 (day, 30, "31 Dec 16:33"), (day, 8, "31 Dec"), (size, 30, "2 bytes"), (folders.Tile("a", "text"), 30, "")):
            self.assertEqual(tile.second(room), text)

    def test_a_folder_opens_by_its_name(self):
        for name in ("papers", "my photos", ".config"):
            os.mkdir(os.path.join(self.here, name))
        ui = self.window().ui
        ui.folder = self.here
        for line, name in (("open the folder papers", "papers"), ("open papers", "papers"), ("go to the papers folder", "papers"), ("show files in papers", "papers"), ("open the folder called my photos", "my photos"),
                           ("open folder .config", ".config")):
            self.assertEqual(files.folder_named(ui, line), os.path.join(self.here, name), line)
        for line in ("browse files", "open a folder", "open the folder nothing", "open"):
            self.assertIsNone(files.folder_named(ui, line), line)

    def test_two_with_one_name_are_two(self):
        """In what a search found, and in the Trash. Delete must only take the one that was chosen."""
        for name in ("one", "two"):
            os.mkdir(os.path.join(self.here, name))
            with open(os.path.join(self.here, name, "same.txt"), "w") as f:
                f.write(name)
        paths = [os.path.join(self.here, n, "same.txt") for n in ("one", "two")]
        for keys in ("\x05 \x1b[3~", " \x1b[3~", "\x1b[3~"):          # chosen with Space, or only standing on it
            with mock.patch.object(files, "trash") as one, mock.patch.object(files, "trash_many") as many:
                w = self.window(list(keys), src=places.Found("Find", paths))
                w.run()
            many.assert_not_called()
            self.assertEqual(one.call_args[0][1], paths[0])
        w = self.window()
        w.ui.sure = lambda *a, **k: True
        for path in paths:
            files.trash(w.ui, path)
        w = self.window(src=places.Trash())
        self.assertEqual([t.name for t in w.tiles], ["same.txt", "same.txt"])
        w.press(" ", w.tiles, w.tiles[1], 5)
        with mock.patch.object(files, "delete_for_good") as one, mock.patch.object(files, "delete_many") as many:
            w.press("delete", w.tiles, w.tiles[1], 5)
        many.assert_not_called()
        self.assertEqual(one.call_args[0][1], w.tiles[1].path)

    def test_trash_shows_name_size_and_where_it_was(self):
        self.make("letter.txt")
        path = os.path.join(self.here, "letter.txt")
        w = self.window()
        files.trash(w.ui, path)
        self.assertFalse(os.path.exists(path))
        w = self.window(src=places.Trash(), cols=100, rows=30)
        w.draw(w.tiles)
        text = w.ui.scr.text()
        self.assertIn("letter.txt", text)
        self.assertIn("here", text)
        self.assertEqual([t.kind for t in w.tiles if t.real], ["text"])
        self.assertEqual(w.src.thing([t for t in w.tiles if t.real][0]).kind, "trashed")
        self.assertEqual(w.src.here(w.ui, False).kind, "trashhere")

    def test_a_folder_in_the_trash_doesnt_show_where_the_trash_is(self):
        self.make("shop/")
        with open(os.path.join(self.here, "shop", "x.txt"), "w") as f:
            f.write("x")
        w = self.window()
        w.ui.sure = lambda *a, **k: True
        files.trash(w.ui, os.path.join(self.here, "shop"))
        w = self.window(src=places.Trash())
        inside = w.src.open(w.ui, next(t for t in w.tiles if t.real))
        w = self.window(src=inside)
        w.draw(w.tiles)
        text = w.ui.scr.text()
        for words in ("x.txt", "to the Trash", "1 thing in shop, in the Trash"):
            self.assertIn(words, text)
        self.assertNotIn(self.dir, text)
        self.assertIsInstance(inside.up(), places.Trash)

    def test_a_zip_file_opens_like_a_folder(self):
        self.make("docs/")
        with open(os.path.join(self.here, "docs", "read me.txt"), "w") as f:
            f.write("x" * 50)
        subprocess.run(["tar", "czf", "docs.tar.gz", "docs"], cwd=self.here, check=True)
        src = places.Packed(os.path.join(self.here, "docs.tar.gz"))
        w = self.window()
        self.assertTrue(src.look(w.ui))
        self.assertEqual([(t.name, t.kind) for t in src.tiles(w.ui) if t.real], [("docs", "folder")])
        inside = src.open(w.ui, next(t for t in src.tiles(w.ui) if t.real))
        self.assertEqual([t.name for t in inside.tiles(w.ui) if t.real], ["read me.txt"])

    def test_the_screen_logs_has_the_folders_and_the_jobs(self):
        area = spec.BY_NAME["Keep it running"]
        sub = next(s for s in area["subs"] if s["name"] == "Logs")
        for size in ((24, 80), (30, 100), (24, 124), (42, 124)):
            a = app(*size)
            a.stack.append(a.sub_screen(area, sub))
            seen, scr = "", a.stack[-1]
            for _ in range(len(scr.items) + 3):
                a.draw()
                self.assertTrue(not scr.sel or scr.sel in a.regions, a.scr.text())
                self.assertEqual(sum(ln.count("\u250c") for ln in a.scr.lines()), sum(ln.count("\u2514") for ln in a.scr.lines()), a.scr.text())
                seen += a.scr.text()
                a.wheel(True)
            for words in ("~/jpp-reports", "/var/log", "Live log", "Recent errors", "Search logs", "Create a report"):
                self.assertIn(words, seen)
            self.assertNotIn("Kernel and ha", [ln for ln in seen.splitlines() if "\u2026ssages" in ln])

    def test_text_and_other_files_are_told_apart(self):
        self.make("a.log", "b.conf", "c.zip", "d.png", "e.txt")
        with open(os.path.join(self.here, "f"), "wb") as f:
            f.write(b"\x7fELF....")
        kinds = {n: places.kind_of(os.path.join(self.here, n)) for n in ("a.log", "b.conf", "c.zip", "d.png", "e.txt", "f")}
        self.assertEqual(kinds, {"a.log": "text", "b.conf": "text", "c.zip": "packed", "d.png": "other", "e.txt": "text", "f": "program"})


if __name__ == "__main__":
    unittest.main()
