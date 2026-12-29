import os
import subprocess
import tempfile
import unittest

import helpers  # noqa: F401
from jpp import files


def run(lines):
    for line in lines:
        subprocess.run(["sh", "-c", line], check=True)


class Paste(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        self.old_trash, files.TRASH = files.TRASH, os.path.join(self.dir, "trash")
        self.addCleanup(setattr, files, "TRASH", self.old_trash)
        self.a, self.b = os.path.join(self.dir, "a"), os.path.join(self.dir, "b's folder")
        os.mkdir(self.a), os.mkdir(self.b)

    def write(self, folder, name, text):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def read(self, folder, name):
        with open(os.path.join(folder, name)) as f:
            return f.read()

    def test_copy_move_replace_and_undo(self):
        for name in ["plain.txt", "it's $HOME `x`.txt", "-rf", "new\nline"]:
            for mode in ("copy", "move"):
                for replace in (False, True):
                    with self.subTest(name=name, mode=mode, replace=replace):
                        src = self.write(self.a, name, "new")
                        if replace:
                            self.write(self.b, name, "old")
                        cmds, undo = files.plan(mode, src, self.b, name, replace)
                        run(cmds)
                        self.assertEqual(self.read(self.b, name), "new")
                        self.assertEqual(os.path.exists(src), mode == "copy")
                        run(undo)
                        self.assertEqual(self.read(self.a, name), "new")
                        self.assertEqual(os.listdir(self.b), [name] if replace else [])
                        if replace:
                            self.assertEqual(self.read(self.b, name), "old")
                            os.remove(os.path.join(self.b, name))

    def test_folders_do_not_nest(self):
        os.mkdir(os.path.join(self.a, "site"))
        self.write(os.path.join(self.a, "site"), "index.html", "new")
        os.mkdir(os.path.join(self.b, "site"))
        cmds, undo = files.plan("copy", os.path.join(self.a, "site"), self.b, "site", True)
        run(cmds)
        self.assertEqual(os.listdir(os.path.join(self.b, "site")), ["index.html"])
        run(undo)
        self.assertEqual(os.listdir(os.path.join(self.b, "site")), [])

    def test_free_name(self):
        self.write(self.a, "r.pdf", "")
        self.assertEqual(files.free_name(self.a, "r.pdf"), "r (2).pdf")
        self.write(self.a, "r (2).pdf", "")
        self.assertEqual(files.free_name(self.a, "r.pdf"), "r (3).pdf")
        self.assertEqual(files.free_name(self.a, "new"), "new")

    def test_refusals(self):
        inner = os.path.join(self.a, "inner")
        os.mkdir(inner)
        self.assertIn("inside itself", files.refusal("copy", self.a, inner))
        self.assertIn("inside itself", files.refusal("move", self.a, self.a))
        self.assertIn("isn't there", files.refusal("copy", "/nowhere/x", self.a))
        self.assertIn("needs", files.refusal("move", "/etc", self.a))
        self.assertIsNone(files.refusal("copy", "/etc/hostname", self.a))
        self.assertIsNone(files.refusal("move", self.a, self.b))
        os.makedirs(os.path.join(files.TRASH, "1"))
        self.assertIn("already", files.refusal("move", os.path.join(files.TRASH, "1"), files.TRASH))
        self.assertIsNone(files.refusal("move", os.path.join(files.TRASH, "1"), self.a))


if __name__ == "__main__":
    unittest.main()
