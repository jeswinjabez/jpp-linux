"""Opens every job of j++ on a real machine and answers its questions, to find crashes.

look, esc and menus change nothing: every command that isn't known to only look is stopped, also where j++ itself
wouldn't ask. Notes and settings of j++ go to a new folder in /tmp.

    python3 robot.py look [action ...]    never says yes, so nothing changes
    python3 robot.py esc                  presses Esc at the first question
    python3 robot.py menus [action ...]   opens the menu of everything the lists and pages show, and starts each line of it
    sudo JPP_BREAK_THIS_MACHINE=yes python3 robot.py do ACTION [answer ...]    really does one job
"""
import os
import random
import re
import signal
import sys
import tempfile
import time
import traceback

if __name__ == "__main__" and sys.argv[1:2] not in (["look"], ["esc"], ["menus"], ["do"]):
    sys.exit(__doc__)
if __name__ == "__main__" and sys.argv[1] != "do":
    os.environ["HOME"] = tempfile.mkdtemp(prefix="jpp-robot-")          # before j++ looks where it is

from helpers import QuietApp
from jpp import guard, history, match, menus, spec
from jpp.steps import ACTIONS
from jpp.things import about
from jpp.ui import clean_lines

SAMPLE = {"person": "anita", "group": "developers", "site": "shop", "domain": "shop.example.com", "database": "shopdb", "table": "orders", "dbuser": "anitadb", "app": "grafana", "image": "redis:7", "port": "8443", "ip": "10.0.0.9",
          "country": "china", "daemon": "nginx", "path": "/srv/x", "to": "/srv/y", "host": "web1", "server": "web1", "service": "nginx", "package": "htop", "name": "report", "n": "15", "size": "100M", "time": "14:30", "date": "2027-01-31", "zone": "Europe/Berlin",
          "url": "http://127.0.0.1/", "text": "uptime -p", "job": "nightly", "volume": "pgdata", "role": "viewer", "dir": "x", "vm": "web2", "lxc": "test1", "device": "anita-phone", "email": "anita@example.com"}
WORDS = [("address or range|which address|new address|own address|allow|gateway|router", "10.0.0.9"), ("port", "8443"), ("domain|look up", "shop.example.com"), ("mail address|which address\\?|email|mails come", "anita@example.com"),
         ("web address|website|url", "http://127.0.0.1/"), ("date|day", "2027-01-31"), ("time|when", "14:30"), ("how many|percent|minutes|number|days|size", "15"), ("folder|file|path", "/srv/x"), ("password", "Correct-Horse-9"),
         ("command|script", "uptime -p"), ("name|user|group|login", "anita"), ("sql", "SELECT 1;"), ("image", "redis:7"), ("host|server", "10.0.0.9")]


import curses  # noqa: E402
curses.raw = curses.noraw = curses.cbreak = lambda *a: None


class Lost(Exception):
    pass


class Robot(QuietApp):
    def __init__(self, mode, answers=(), seed=0):
        super().__init__(answers, yes=mode == "do")
        self.mode, self.log, self.asked, self.crash = mode, [], 0, None
        self.dice = random.Random(seed)
        self.things = []

    def count(self):
        self.asked += 1
        if self.asked > 60:
            raise Lost("asks for ever: " + " | ".join(self.log[-4:]))

    def maybe(self, items=()):
        """Answers that start with ? are only for a question that has them. Drops the ones that don't fit now."""
        while self.answers and isinstance(self.answers[0], str) and self.answers[0].startswith("?"):
            if any(self.answers[0][1:].lower() in t.lower() for t in items):
                self.answers[0] = self.answers[0][1:]
                return True
            self.answers.pop(0)
        return False

    def ask(self, question, default="", secret=False, empty=False):
        self.count()
        self.maybe()
        if self.answers:
            a = self.answers.pop(0)
        elif self.mode == "esc":
            a = None
        elif self.mode == "do":
            assert default or empty, f"asked for an answer: {question}"
            a = default
        else:
            a = default or ("" if empty and self.dice.random() < .5 else next((w for r, w in WORDS if re.search(r"\b(%s)" % r, question.lower())), "report"))
            if self.asked > 12 and self.dice.random() < .5:
                a = None
        self.log.append(f"ask {question!r} -> {a!r}")
        return a

    def choose(self, title, items, hint="", status="health", heads=None, start=0, things=None):
        self.count()
        self.things += [(about(things, n, t), self.running) for n, t in enumerate(items)]
        assert items or self.mode, title
        for it in items:
            assert isinstance(it, str), (title, it)
        self.maybe(items)
        if self.answers:
            a = self.answers.pop(0)
            if isinstance(a, str):
                found = [i for i, t in enumerate(items) if a.lower() in t.lower()]
                assert found, f"{a!r} isn't in {title}: {items}"
                a = found[0]
        else:
            assert self.mode != "do" or self.changed, f"asked for an answer: {title} {items[:20]}"      # done, and the list is back: Esc
            a = None if self.mode in ("esc", "do") or not items or self.asked > 10 else self.dice.randrange(min(len(items), 12))
        self.log.append(f"choose {title!r} {[t[:60] for t in items[:12]]} -> {a}")
        return a

    def sure(self, title, lines, level, name=None, yes="", no="", told=()):
        for ln in lines:
            assert isinstance(ln, str), (title, ln)
        self.log.append(f"confirm {title!r} level {level}\n      " + "\n      ".join([f"{q}: {a}" for q, a in told] + lines))
        return super().sure(title, lines, level, name, told=told)

    def page(self, title, text, command=None, status="health", things=None):
        assert isinstance(text, str), title
        things = getattr(text, "things", None) if things is None else things
        self.things += [(about(things, n, t), self.running) for n, t in enumerate(clean_lines(text))]
        self.log.append(f"page {title!r}\n      " + text[:1500].replace("\n", "\n      "))
        super().page(title, text, command, status)

    def browse(self, window):
        self.count()
        src = window.src
        chosen = super().browse(window)
        self.log.append(f"boxes {src.crumbs(self)[-1]!r}\n      " + self.pages[-1][1][:1500].replace("\n", "\n      "))
        found = [src.thing(t) for t in self.tiles if t.real] + [src.here(self, False)]
        for t in found:
            if t is not None:
                t.more["wish"] = []                            # what the menu wants from the window with the boxes
        self.things += [(t, self.running) for t in found]
        for t in self.tiles[:40]:                              # what is drawn on each box
            assert isinstance(t.name, str) and isinstance(t.second(), str) and isinstance(t.kind, str) and isinstance(t.more, str), vars(t)
        if self.mode == "look" and not src.picks and self.tiles and self.asked < 6:
            t = self.dice.choice(self.tiles[:12])
            if t.real:
                self.log.append(f"open the box {t.name!r}")
                deeper = src.open(self, t)
                if deeper:
                    self.browse(type(window)(self, deeper))
        return chosen

    def read(self, window, tell=""):
        self.log.append(f"text {window.title!r} {window.why}\n      " + "\n      ".join(window.note.lines[:20])[:1500])
        assert window.feed or window.note.lines, window.title
        super().read(window, tell)

    def say(self, text, bad=False):
        assert isinstance(text, str)
        super().say(text, bad)
        text, bad = self.heard[-1], self.msg_bad                       # what the screen really shows
        if not self.log or self.log[-1] != f"say {'BAD ' if bad else ''}{text}":
            self.log.append(f"say {'BAD ' if bad else ''}{text}")

    def fail(self, title, text="", command=None, why=None):
        self.log.append(f"fail {title}\n      " + (text or "")[:800].replace("\n", "\n      "))
        super().fail(title, text, command, why=why)

    def interactive(self, cmd, root=False, wait=True, note=""):
        if self.mode != "do":
            self.log.append(f"interactive {cmd}")
            return 0
        return super().interactive(cmd, root, wait, note)

    def getkey(self):
        if self.mode == "do" and sys._getframe(1).f_code.co_name == "run_now":      # somebody who waits until the backup is ready
            time.sleep(0.2)
            return None
        return "esc"

    def getclick(self):
        return "esc"

    def may_change(self, title=""):
        """This comes right before a change that j++ doesn't ask about."""
        if self.mode != "do":
            fine = title.startswith(("download ", "edit /"))        # after these, j++ asks before the change itself
            self.log.append(f"{'first' if fine else 'unasked'} {title!r}")
            return False
        return super().may_change(title)

    def capture(self, cmd, root=False, input_text=None, timeout=60, look=False):
        if self.mode != "do" and not look and not guard.read_only(cmd):
            self.log.append(f"stopped {cmd}")
            return 1, "The robot only looks."
        return super().capture(cmd, root, input_text, timeout, look)

    def edit(self, *a, **k):
        return None

    def copy_out(self, text):
        assert isinstance(text, str) and text
        self.log.append(f"copy {text!r}")

    def safely(self, fn):
        self.warned, self.changed = None, False
        try:
            fn()
        except (Lost, AssertionError, Exception) as e:
            if e.__class__.__name__ in ("Stop", "Back"):
                return
            self.crash = traceback.format_exc()
        except SystemExit as e:
            self.crash = f"SystemExit {e}"


def said_for(action):
    """What a sentence for this job would tell it."""
    out = []
    for p in spec.PHRASES.get(action, []):
        slots = re.findall(r"\{(\w+)\}", p)
        if slots and slots not in [s for s, _ in out]:
            line = re.sub(r"\{(\w+)\}", lambda m: SAMPLE[m.group(1)], p).replace("(", "").replace(")", "")
            out.append((slots, line))
    return [line for _, line in out]


def one(action, mode, line=None, answers=(), seed=0):
    ui = Robot(mode, answers, seed)
    start = time.time()
    if line:
        ui.typed = line
        target, said = match.names_in(line, action)
        ui.run_action(action, target, said)
    else:
        ui.run_action(action)
    return ui, time.time() - start


def all_menus(actions):
    """Find everything that has a menu, open it, and start each of its lines without ever saying yes."""
    found, crashes, lines = {}, 0, 0
    for action in actions:
        for seed in (1, 2, 3):
            signal.alarm(90)
            try:
                ui, _ = one(action, "look", seed=seed)
            except Lost as e:
                print(f"SLOW {action}: {e}")
                continue
            finally:
                signal.alarm(0)
            for t, where in ui.things:
                if t:
                    alike = [k for k in found if k[0] == t.kind]
                    if (t.kind, str(t.name)) not in found and len(alike) < 12:
                        found[t.kind, str(t.name)] = t, where
    for (kind, name), (t, where) in sorted(found.items()):
        ui = Robot("look")
        ui.stack, ui.running = [ui.home()], where
        try:
            entries = menus.jobs_for(ui, t)
            assert entries, "an empty menu"
        except Exception:
            crashes += 1
            print(f"CRASH menu of {t!r}\n{traceback.format_exc()[-900:]}")
            continue
        if os.environ.get("ALL"):
            print(f"== {menus.head(t)}  ({kind}, from {where})\n   " + " \u00b7 ".join(e.label + " \u2020\u2021"[e.mark:e.mark + 1].strip() * bool(e.mark) for e in entries))
        for e in entries:
            lines += 1
            ui, done = Robot("look", seed=1), len(history.load())
            ui.stack, ui.running = [ui.home()], where
            signal.alarm(90)
            try:
                ui.safely(lambda: e.start(ui, t))
            except Lost as why:
                ui.crash = f"slow: {why}"
            finally:
                signal.alarm(0)
            asked = any(x.startswith("confirm") for x in ui.log)
            if ui.crash or (len(history.load()) > done or any(x.startswith("unasked") for x in ui.log)) and not asked and e.mark:
                crashes += 1
                print(f"CRASH {kind} {name}: {e.label}\n   " + "\n   ".join(ui.log[-6:]) + "\n" + (ui.crash or "it has a mark and didn't ask")[-900:])
            elif os.environ.get("ALL"):
                print(f"-- {e.label}\n      " + "\n      ".join(x[:400] for x in ui.log[-4:]))
            if asked and not e.mark and e.does in ACTIONS and LEVEL.get(e.does) == 0:
                print(f"asks without a mark: {kind} {name}: {e.label}")
    print(f"{len({k for k, _ in found})} kinds ({', '.join(sorted({k for k, _ in found}))}), {len(found)} things, {lines} lines, {crashes} crashes")
    print("not seen here: " + ", ".join(sorted(set(menus.MENUS) - {k for k, _ in found} - {"card", "job"})))
    sys.exit(1 if crashes else 0)


LEVEL = {o["action"]: o["level"] for _, _, o in spec.every()}


def alarm(*_):
    raise Lost("took more than 90 seconds")


def main():
    mode, rest = sys.argv[1], sys.argv[2:]
    if mode == "do":
        if os.environ.get("JPP_BREAK_THIS_MACHINE") != "yes":
            sys.exit(__doc__)
        action, *answers = rest
        line = None
        if " " in action:
            line = action
            results, _ = match.match(line)
            action = results[0][1]
            print("does:", action)
        ui, took = one(action, mode, line, [None if a == "-" else a for a in answers])
        print("\n".join(ui.log))
        print(ui.crash or "fine", f"{took:.1f}s", f"answers left: {ui.answers}" if ui.answers else "")
        sys.exit(1 if ui.crash else 0)
    actions = rest or [o.action for o in spec.OPTIONS] if hasattr(spec, "OPTIONS") else rest or list(ACTIONS)
    signal.signal(signal.SIGALRM, alarm)
    if mode == "menus":
        all_menus(actions)
    crashes = 0
    for action in actions:
        tries = [(None, s) for s in ((0,) if mode == "esc" else (1, 2, 3))] + ([(ln, 5) for ln in said_for(action)] if mode != "esc" else [])
        seen = set()
        for line, seed in tries:
            signal.alarm(90)
            done = len(history.load())
            try:
                ui, took = one(action, mode, line, seed=seed)
            except Lost as e:
                print(f"SLOW {action} {line or ''}: {e}")
                continue
            finally:
                signal.alarm(0)
            if os.environ.get("ALL") and str(ui.log) not in seen:
                seen.add(str(ui.log))
                print(f"== {action} {line or ''} ({took:.1f}s)\n   " + "\n   ".join(ui.log))
            if LEVEL.get(action) and (len(history.load()) > done or any(x.startswith("unasked") for x in ui.log)) and not any(x.startswith("confirm") for x in ui.log):
                crashes += 1
                print(f"CRASH {action} {line or ''}: its card says it asks first, and it didn't")
            if ui.crash:
                crashes += 1
                print(f"CRASH {action} {line or ''}\n   " + "\n   ".join(ui.log[-6:]) + "\n" + ui.crash[-900:])
            elif took > float(os.environ.get("SLOW", 8)):
                print(f"slow {action} {line or ''}: {took:.0f}s")
    print(f"{len(actions)} jobs, {crashes} crashes")
    sys.exit(1 if crashes else 0)


if __name__ == "__main__":
    main()
