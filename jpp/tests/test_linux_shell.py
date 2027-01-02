"""L: the Linux shell starts in the folder that was open last, under the commands of what was done, and j++ goes on where it ended."""
import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import history, system, trail
from test_screens import make


class LinuxShell(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home, here = os.path.realpath(home.name), os.getcwd()
        self.addCleanup(os.chdir, here)
        for p in (mock.patch.dict(os.environ, HOME=self.home), mock.patch.object(history, "DIR", self.home),
                  mock.patch.object(history, "FILE", self.home + "/history.jsonl"), mock.patch.object(history, "audit", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)

    def shell(self, a, typed):
        """Press L and type something in the real bash, with the setting that bash-completion turns on."""
        a.may_change = lambda *x: True
        a.leave = a.come_back = lambda *x: None
        a.in_terminal = lambda argv, **k: setattr(self, "bash", subprocess.run(argv, input=typed, text=True, capture_output=True, timeout=20))
        with open(self.home + "/.bashrc", "w") as f:
            f.write("shopt -s extglob\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            a.linux_shell()
        return out.getvalue()

    def test_same_folder_there_and_back(self):
        a = make()
        os.makedirs(self.home + "/one/two words")
        a.folder = self.home + "/one"
        self.shell(a, "pwd\ncd 'two words'\nj++\necho still here\n")
        self.assertIn(self.home + "/one\n", self.bash.stdout)
        self.assertNotIn("still here", self.bash.stdout)            # j++ goes back
        self.assertNotIn("syntax error", self.bash.stderr)
        self.assertEqual((a.folder, os.getcwd()), (self.home + "/one/two words",) * 2)
        self.shell(a, "pwd\nexit\n")
        self.assertIn("two words\n", self.bash.stdout)
        a.folder = self.home + "/gone"
        self.shell(a, "exit\n")                                     # no crash

    def test_back_from_the_shell_of_somebody_else(self):
        """There, j++ can only end that shell. Then the one that j++ opened ends too, but not after any other error."""
        a = make()
        self.shell(a, "bash -c 'exit 3'\necho code $?\nbash -c 'kill -HUP $$'\necho still here\n")
        self.assertIn("code 3\n", self.bash.stdout)
        self.assertNotIn("still here", self.bash.stdout)

    def test_it_shows_what_ran(self):
        a = make()
        here = mock.patch.object(trail, "program", return_value=True)       # ufw may not be on this computer
        here.start()
        self.addCleanup(here.stop)
        self.assertEqual(self.shell(a, "exit\n").strip(), "")
        history.add("Turned on the firewall", "sudo ufw enable; sudo ufw status")
        history.add("Linux command", "uptime", look=True)
        text = self.shell(a, "exit\n")
        self.assertRegex(text, r"What j\+\+ ran:\n\n\d\d:\d\d  Turned on the firewall\n       \$ (?:sudo )?ufw enable; (?:sudo )?ufw status\n\d\d:\d\d  \$ uptime\n")
        self.assertEqual(make().trail.above(), [])                  # what ran before j++ was opened isn't shown

    def test_the_up_arrow_has_the_commands_and_bash_keeps_none(self):
        """They are in the list of bash, before what is typed there. The file they came in is gone, and ~/.bash_history has only what was typed."""
        a = make()
        a.trail.add("Opened /etc", "cd /etc")
        a.trail.add("Linux command", "echo one two", typed=True)
        os.makedirs(self.home + "/.cache/jpp", exist_ok=True)
        with open(self.home + "/.bash_history", "w") as f:
            f.write("before\n")
        self.shell(a, "ls ~/.cache/jpp\nhistory\nexit\n")
        lines = [" ".join(ln.split()[1:]) for ln in self.bash.stdout.splitlines() if ln.split()[:1] and ln.split()[0].isdigit()]
        self.assertEqual(lines[:3], ["before", "cd /etc", "echo one two"])
        self.assertNotIn("lshell.list", self.bash.stdout)
        with open(self.home + "/.bash_history") as f:
            self.assertEqual(f.read().split("\n")[:3], ["before", "ls ~/.cache/jpp", "history"])
        self.assertFalse(os.path.exists(self.home + "/.cache/jpp/lshell.list"))


class Disk(unittest.TestCase):
    def test_counted_like_df(self):
        """Linux keeps some room for itself. A disk is full when nobody can write any more, not later."""
        for used, free, want in ((95, 0, 100), (40, 55, 43), (0, 95, 0)):
            with mock.patch.object(system.shutil, "disk_usage", lambda p: mock.Mock(total=100, used=used, free=free)):
                self.assertEqual(system.disk_percent(), want)


if __name__ == "__main__":
    unittest.main()
