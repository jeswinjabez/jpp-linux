"""A j++ without a screen: answers questions by itself and remembers what was shown."""
import os
import subprocess
import sys

sys.dont_write_bytecode = True
_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, _SRC if os.path.isdir(_SRC) else "/usr/lib/jpp")

from jpp import live, lookonly  # noqa: E402
from jpp.app import App  # noqa: E402


class FakeScreen:
    def getmaxyx(self):
        return 40, 100

    def __getattr__(self, name):
        return lambda *a, **k: None


class QuietApp(App):
    """The real App with the real actions; only drawing and questions are replaced."""

    def __init__(self, answers=(), yes=True):
        self.said, self.pages, self.confirmed = [], [], []
        self.answers, self.yes = list(answers), yes
        super().__init__(FakeScreen())

    def setup_curses(self):
        self.live = live.Live()
        self.live.start = lambda: None

    def draw(self, *a, **k):
        pass

    def leave(self):
        pass

    def come_back(self):
        self.health_cache = None

    def set_mouse(self, on):
        pass

    def say(self, text, bad=False):
        super().say(text, bad)
        self.said.append(text)

    def page(self, title, text, command=None, status="health", things=None):
        self.pages.append((title, text))

    def ask(self, question, default="", secret=False, empty=False):
        return self.answers.pop(0) if self.answers else default or None

    def choose(self, title, items, hint="", status="health", heads=None, start=0, things=None, toggle=None):
        return self.answers.pop(0) if self.answers else None

    def sure(self, title, lines, level, name=None, yes="", no="", told=()):
        self.confirmed.append((title, [f"{q}: {a}" for q, a in told] + lines, level))
        return bool(self.yes) and self.may_change(title)

    def fill_in(self, form, came_back=False):
        """The questions of a form, one by one."""
        form.settle()
        for _ in range(80):
            f = form.missing()
            if not f:
                return True
            if form.answers[f.key].why:
                self.say(form.answers[f.key].why, bad=True)
            if f.kind == "pick":
                i = self.choose(form.title, [t for _, t in f.pairs], hint=f.hint)
                if i is None:
                    return False
                form.take(f, choice=i)
            else:
                text = self.ask(f.question, f.default, secret=f.kind == "secret", empty=f.optional)
                if text is None:
                    return False
                form.take(f, text)
            form.settle()
        raise AssertionError(f"asks for ever: {form.title}, {f.name}")

    def press_enter(self, text):
        pass

    typing = "y\n" * 20                 # what a person types at the questions of other programs

    def in_terminal(self, cmd, env=None):
        p = subprocess.run(cmd, input=self.typing, env=env, capture_output=True, text=True)
        self.terminal = p.stdout + p.stderr
        return p.returncode


__all__ = ["QuietApp", "lookonly"]
