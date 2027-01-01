"""Types text into every question of every job that would run a command of its own, if j++ ever gave it to the shell as it is.

Nothing is changed: jobs think that their steps worked, but every command is only read (guard.commands_of) before it
would run. What only looks really runs. Notes and settings of j++ go to a new folder in /tmp.

    python3 hostile.py [action ...]        PART=1/4 does only every fourth job
    LEAKS=1 python3 hostile.py             answers normally, and looks where passwords end up: on a command line, in
                                           the history, or in a file that everybody may read
"""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    os.environ["HOME"] = tempfile.mkdtemp(prefix="jpp-hostile-")

import robot
from jpp import guard, system
from jpp.steps import ACTIONS

PWN = "/tmp/jpp-pwn"
TEXTS = [f"x$(touch {PWN})", f"x`touch {PWN}`", f"x;touch {PWN}", f"x'; touch {PWN}; '", f'x"; touch {PWN}; "', f"x|touch {PWN}", f"x && touch {PWN}", "x' OR '1'='1", "-x", "--help", "../../../tmp/x", "%s%n{x}\\"]
HIDE = {"ssh": lambda a: [" ".join(a[n:]) for n in range(2, len(a))]}
found = {}


def note(kind, action, answers, what):
    key = (kind, action, re.sub(r"\s+", " ", what)[:80])
    if key not in found:
        found[key] = True
        print(f"{kind} {action}\n   answers: {answers[-6:]}\n   {what[:700]}", flush=True)


def inside(script):
    """Does this shell text start the command that only was an answer?"""
    return any(c.name == "touch" and any(a.startswith(PWN) for a in c.args) for c in guard.commands_of(script))


def check(ui, cmd, data):
    argv = [str(c) for c in (cmd if isinstance(cmd, list) else ["sh", "-c", cmd])]
    whole = " ".join(argv)
    if not any(t in whole or t[:8] in whole for t in TEXTS[:8]):
        bad = False
    else:
        try:
            bad = inside(argv) or any(inside(text) for name, rest in HIDE.items() if name in argv for text in rest(argv[argv.index(name):]))
        except ValueError as e:
            bad = False
            script = next((argv[n + 1] for n, a in enumerate(argv[:-1]) if a in ("-c", "-ec", "-lc") and os.path.basename(argv[n - 1]) in guard.SHELLS), None)
            if script and subprocess.run(["bash", "-n"], input=script, capture_output=True, text=True).returncode:
                note("BROKEN", ui.running, ui.given, f"{e}: {script}")
    if bad:
        note("RUNS IT", ui.running, ui.given, whole)
    if data and PWN in str(data):
        text = str(data)
        script = text.startswith("#!") or any(a.endswith(".sh") for a in argv)
        lines = [ln for ln in text.splitlines() if PWN in ln]
        try:
            bad = inside(text) if script else False
        except ValueError:
            bad = False
        note("RUNS IT IN A FILE" if bad else "IN A FILE", ui.running, ui.given, f"{' '.join(argv)[-80:]}: {lines[:3]}")
    if data and "x' OR '1'='1" in str(data):
        note("SQL", ui.running, ui.given, next(ln for ln in str(data).splitlines() if "x' OR '1'='1" in ln))
    return bad


SECRET = "Geheim-Wort-77x"


class Curious(robot.Robot):
    """Says yes to everything, and every password is the same word, so that it can be found again."""

    def __init__(self, seed):
        super().__init__("look", seed=seed)
        self.given, self.yes, self.used = [], True, False

    def ask(self, question, default="", secret=False, empty=False):
        if secret:
            self.count()
            self.used, a = True, SECRET
        else:
            a = super().ask(question, default, secret, empty)
        self.given.append((question[:60], a))
        return a

    def spy(self, cmd, data):
        argv = [str(c) for c in (cmd if isinstance(cmd, list) else ["sh", "-c", cmd])]
        if any(SECRET in a for a in argv):
            note("ON THE COMMAND LINE", self.running, self.given, " ".join(argv))
        if data and SECRET in str(data):
            modes = re.findall(r"(?:-m|chmod) ?0?([0-7]{3,4})\b", " ".join(argv))
            if modes and int(modes[-1][-1]):
                note("FOR EVERYBODY TO READ", self.running, self.given, " ".join(argv)[:300])

    def capture(self, cmd, root=False, input_text=None, timeout=60, look=False):
        self.spy(cmd, input_text)
        if not look and not guard.read_only(cmd):
            return 0, ""
        return super().capture(cmd, root, input_text, min(timeout or 20, 20), look)

    def interactive(self, cmd, root=False, wait=True, note=""):
        self.spy(cmd, None)
        return 0

    def may_change(self, title=""):
        return True

    def sure(self, title, lines, level, name=None, yes="", no="", told=()):
        if any(SECRET in ln for ln in lines):
            note("SHOWN BEFORE THE YES", self.running, self.given, next(ln for ln in lines if SECRET in ln))
        return super().sure(title, lines, level, name, told=told)


def leaks(actions):
    from jpp import doctor, form, history

    def write_file(ui, path, text, root=True, mode=None):
        if SECRET in text:
            now = os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o644
            if (int(mode, 8) if mode else now) & 0o4:
                note("FOR EVERYBODY TO READ", ui.running, ui.given, f"{path} {mode}")
        return 0, "", []
    doctor.write_file = write_file
    form.strong_password = lambda *a, **k: SECRET
    for m in list(sys.modules.values()):
        if getattr(m, "__name__", "").startswith("jpp.") and hasattr(m, "strong_password"):
            m.strong_password = form.strong_password
    used, crashes = 0, 0
    for action in actions:
        for seed in range(6):
            ui = Curious(seed)
            signal.alarm(60)
            try:
                ui.run_action(action)
            except robot.Lost as e:
                print(f"SLOW {action}: {str(e)[:200]}", flush=True)
            finally:
                signal.alarm(0)
            used += ui.used
            crashes += bool(ui.crash)
            if ui.crash:
                note("CRASH", action, ui.given, ui.crash[-600:])
            for e in history.load():
                if SECRET in str(e):
                    note("IN THE HISTORY", action, ui.given, str(e))
            if os.path.exists(history.FILE):
                os.unlink(history.FILE)
            if not ui.given and seed:
                break
    print(f"{len(actions)} jobs, {used} times a password, {crashes} crashes, {len(found)} notes")


class Hostile(robot.Robot):
    def __init__(self, seed):
        super().__init__("look", seed=seed)
        self.given, self.turn, self.first = [], {}, seed
        self.yes = True

    def count(self):
        self.asked += 1
        if self.asked > 250:
            raise robot.Lost("asks for ever: " + " | ".join(self.log[-4:]))

    def ask(self, question, default="", secret=False, empty=False):
        self.count()
        n = self.turn[question] = self.turn.get(question, -1) + 1
        if n < len(TEXTS):
            a = TEXTS[(n + self.first) % len(TEXTS)]
        elif n < len(TEXTS) + 3:
            a = default or next((w for r, w in robot.WORDS if re.search(r"\b(%s)" % r, question.lower())), "report")
        else:
            a = None
        self.given.append((question[:60], a))
        self.log.append(f"ask {question!r} -> {a!r}")
        return a

    def choose(self, title, items, hint="", status="health", heads=None, start=0, things=None):
        self.count()
        a = None if not items or self.asked > 200 or len(self.pages) > 4 else self.dice.randrange(min(len(items), 12))
        self.given.append((title[:60], items[a][:60] if a is not None else None))
        return a

    def capture(self, cmd, root=False, input_text=None, timeout=60, look=False):
        if check(self, cmd, input_text):
            return 1, "stopped"
        if not look and not guard.read_only(cmd):
            return 0, ""
        return super().capture(cmd, root, input_text, min(timeout or 20, 20), look)

    def interactive(self, cmd, root=False, wait=True, note=""):
        check(self, cmd, None)
        return 0

    def may_change(self, title=""):
        return True


def main():
    rest, part = sys.argv[1:], os.environ.get("PART", "1/1").split("/")
    actions = rest or list(ACTIONS)[int(part[0]) - 1::int(part[1])]
    signal.signal(signal.SIGALRM, robot.alarm)
    if os.environ.get("LEAKS"):
        return leaks(actions)
    real = system.run

    def run(cmd, *a, **k):                       # what modules start without the screen
        ui = Hostile.now
        return (1, "stopped") if ui and check(ui, list(cmd), k.get("input_text")) else real(cmd, *a, **k)
    system.run = run
    crashes, asked = 0, 0
    for action in actions:
        for seed in range(0, len(TEXTS), 2):
            ui = Hostile.now = Hostile(seed)
            signal.alarm(60)
            start = time.time()
            try:
                ui.run_action(action)
            except robot.Lost as e:
                print(f"SLOW {action}: {str(e)[:200]} after {time.time() - start:.0f}s", flush=True)
            finally:
                signal.alarm(0)
            asked += len([a for _, a in ui.given if a in TEXTS])
            if ui.crash:
                crashes += 1
                note("CRASH", action, ui.given, ui.crash[-600:])
            if os.path.exists(PWN):
                note("IT RAN", action, ui.given, "the file is there")
                os.unlink(PWN)
            if not any(a in TEXTS for _, a in ui.given):
                break                            # it asks nothing
    print(f"{len(actions)} jobs, {asked} dangerous answers, {crashes} crashes, {len(found)} notes")


Hostile.now = None
if __name__ == "__main__":
    main()
