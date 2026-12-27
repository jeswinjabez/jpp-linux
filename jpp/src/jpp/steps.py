"""Guided jobs: the questions of a job, one after the other, and then one careful run.

Every job in j++ works the same way. A Walk asks what it needs to know, step by step, and
Esc goes one step back. carry_out() shows exactly what will run, asks, runs it, puts
everything back when a step fails, and remembers how to undo it.
"""
import difflib
import functools
import inspect
import os
import re
import secrets
import shlex
import sys

from . import doctor, history, system
from .theme import S

q = shlex.quote
_HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
# How a job that runs later, or an undo, calls j++ itself.
SELF = "/usr/bin/j++" if _HERE == "/usr/lib/jpp" else f"{sys.executable} {os.path.join(_HERE, 'run.py')}"
ACTIONS = {}                    # action id: function


def action(name):
    """Make a function available as a choice in j++."""
    def keep(fn):
        assert name not in ACTIONS, name
        takes_all = any(p.kind == p.VAR_KEYWORD for p in inspect.signature(fn).parameters.values())

        @functools.wraps(fn)
        def run(ui, target=None, **said):
            return fn(ui, target, **said) if takes_all else fn(ui, target)
        ACTIONS[name] = run
        return run
    return keep


# ---------- the questions ----------

class Stop(Exception):
    """The person doesn't want to go on. Nothing was changed."""


class Back(Exception):
    """One step back."""


class Walk:
    """The steps of one job. The answers so far stay on the screen while the next one is asked."""

    def __init__(self, ui, title, names, memo):
        self.ui, self.title, self.names, self.memo = ui, title, list(names), memo
        self.at, self.replayed, self.shown = 0, 0, []

    def _next(self, name):
        self.at += 1
        n = self.at - 1
        if name in self.names[n:]:
            del self.names[n:self.names.index(name, n)]         # steps that aren't needed this time
        else:
            self.names.insert(n, name)

    def _keep(self, answer, shown=None, asked=True):
        self.shown.append(str(answer if shown is None else shown))
        if asked:
            self.memo.append(answer)
            self.replayed = len(self.memo)
        return answer

    def _again(self):
        """The answer given before, when we came back from a later step. Returns (found, answer)."""
        if self.replayed < len(self.memo):
            self.replayed += 1
            return True, self.memo[self.replayed - 1]
        return False, None

    def rows(self):
        ui, out = self.ui, []
        wide = max([len(n) for n in self.names] + [8])
        for n, name in enumerate(self.names + ["Check it and go ahead"]):
            done, now = n < len(self.shown), n == self.at - 1
            tone = "green" if done else "mauve" if now else "faint"
            mark = S["ok"] if done else S["sel"] if now else " "
            row = [(f" {mark:<2}", ui.at(tone, bold=True)), (f"{n + 1}  ", ui.at("faint")),
                   (f"{name:<{wide}}  ", ui.at("text" if now or done else "faint", bold=now))]
            if done:
                row.append((self.shown[n][:60], ui.at("soft")))
            out.append(row)
        return [[]] + out

    def where(self):
        return f"Step {self.at} of {len(self.names) + 1}"

    def ask(self, name, question, default="", check=None, given=None, secret=False, optional=False):
        """A typed answer. check(text) gives a reason in plain words when it can't be right."""
        self._next(name)
        if given and not (check and check(given)):
            return self._keep(given, asked=False)
        found, old = self._again()
        if found:
            return self._keep(old, "*" * 8 if secret else old or "-", asked=False)
        if given:
            self.ui.say(check(given), bad=True)
        ui = self.ui
        for _ in range(20):
            ui.backdrop = (ui._crumbs(self.title), self.rows(), [(f"{self.where()}: {name}", "plain")], [""])
            try:
                text = ui.ask(question, default,
                              secret=secret, empty=optional)
            finally:
                ui.backdrop = None
            if text is None:
                raise Stop if ui.pending else Back
            why = check(text) if check and (text or not optional) else None
            if not why:
                ui.msg = ""
                return self._keep(text, "*" * 8 if secret else text or "-")
            ui.say(why, bad=True)
        raise Stop

    def pick(self, name, options, given=None, hint="", empty="There's nothing to pick from."):
        """A choice. options: texts, or (value, text) pairs. Returns the value."""
        self._next(name)
        pairs = [o if isinstance(o, tuple) else (o, o) for o in options]
        if given is not None:
            for value, text in pairs:
                if str(value).lower() == str(given).lower() or text.lower() == str(given).lower():
                    return self._keep(value, text.split("   ")[0].strip(), asked=False)
        if not pairs:
            self.ui.say(empty)
            raise Stop
        found, old = self._again()
        if found:
            text = next((t for v, t in pairs if v == old), str(old))
            return self._keep(old, text.split("   ")[0].strip(), asked=False)
        note = [(f"{self.where()}: {name}", "plain")]
        if given is not None:
            note.append((f"There's no {given} here. Pick one from the list.", "bad"))
        i = self.ui.choose(self.title, [t for _, t in pairs], hint=hint, status=note)
        if i is None:
            if self.ui.pending:                 # something else was typed: do that instead
                raise Stop
            raise Back
        return self._keep(pairs[i][0], pairs[i][1].split("   ")[0].strip())

    def path(self, name, question, kind="any", given=None, check=None):
        """A file or folder: typed, or picked from the folder list. kind: any, file or folder."""
        def wrong(text):
            real = absolute(text)
            why = check(real) if check else there(real)
            if not why and kind == "folder" and not check and os.path.isfile(real):
                why = f"{text} is a file. Give a folder."
            if not why and kind == "file" and os.path.isdir(real):
                why = f"{text} is a folder. Give a file."
            return why
        self._next(name)
        if given and not wrong(given):
            return self._keep(absolute(given), asked=False)
        found, old = self._again()
        if found:
            return self._keep(old, asked=False)
        ui = self.ui
        if given:
            ui.say(wrong(given), bad=True)
        while True:
            ui.backdrop = (ui._crumbs(self.title), self.rows(), [(f"{self.where()}: {name}", "plain")], [""])
            try:
                text = ui.ask(question + " (Enter: pick it from a list)", empty=True)
            finally:
                ui.backdrop = None
            if text is None:
                raise Stop if ui.pending else Back
            if not text:
                from . import files
                text = files.pick(ui, kind)
                if ui.pending:
                    raise Stop
                if not text:
                    continue
            why = wrong(text)
            if not why:
                ui.msg = ""
                return self._keep(absolute(text))
            ui.say(why, bad=True)

    def yes(self, name, question_yes, question_no="No"):
        return self.pick(name, [(True, question_yes), (False, question_no)])

    def password(self, name="Password", least=8):
        """A new password: made up by j++ or typed. Returns (password, was it made up)."""
        how = self.pick(name, [("make", "Make a strong one for me   (shown once at the end)"), ("type", "I type it myself")])
        if how == "make":
            found = getattr(self.ui, "made_up", None) or strong_password()
            self.ui.made_up = found
            return found, True
        first = self.ask("Type it", "The new password:", secret=True,
                         check=lambda t: None if len(t) >= least else f"Use at least {least} characters.")
        self.ask("Type it again", "The same password again:", secret=True,
                 check=lambda t: None if t == first else "That isn't the same. Type it again.")
        return first, False


def guided(title, *names):
    """A job with steps: the function gets a Walk after ui. Esc on a step goes back to the one before it."""
    def wrap(fn):
        @functools.wraps(fn)
        def run(ui, target=None, **said):
            memo = []
            ui.made_up = None
            while True:
                try:
                    return fn(ui, Walk(ui, title, names, memo), target, **said)
                except Back:
                    if not memo:
                        ui.say("Stopped. Nothing was changed.")
                        return None
                    memo.pop()
                except Stop:
                    return None
        run.__signature__ = inspect.Signature([
            inspect.Parameter("ui", inspect.Parameter.POSITIONAL_OR_KEYWORD),
            inspect.Parameter("target", inspect.Parameter.POSITIONAL_OR_KEYWORD, default=None),
            inspect.Parameter("said", inspect.Parameter.VAR_KEYWORD)])
        return run
    return wrap


# ---------- can this answer be right? Each gives a reason in plain words, or None ----------

def matches(pattern, why):
    return lambda text: None if re.fullmatch(pattern, text) else why


is_person = matches(r"[a-z_][a-z0-9_.-]{0,31}", "Use small letters, numbers, dots and dashes, and start with a letter. Like: anita")
is_group = matches(r"[a-z_][a-z0-9_-]{0,31}", "Use small letters, numbers and dashes, and start with a letter. Like: developers")
is_name = matches(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", "Use letters, numbers, dots and dashes only, without spaces.")
is_domain = matches(r"(\*\.)?[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*",
                    "That doesn't look like a domain. Like: shop.example.com")
is_host = matches(r"[A-Za-z0-9:]([A-Za-z0-9.:-]*[A-Za-z0-9:])?", "That doesn't look like a name or address. Like: 10.0.0.5 or web1.example.com")
is_path = matches(r"[~/][^\0\n]*", "Give the whole path, starting with /. Like: /srv/reports")
is_email = matches(r"[^@\s]+@[^@\s]+", "That doesn't look like an email address.")
is_url = matches(r"https?://[^\s'\"]+", "Start with http:// or https://")
is_database = matches(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}", "Use letters, numbers, _ and - only.")


def is_port(text):
    ok = text.isdigit() and 0 < int(text) < 65536
    return None if ok else "A port is a number from 1 to 65535."


def is_number(low, high):
    return lambda t: None if t.isdigit() and low <= int(t) <= high else f"Type a number from {low} to {high}."


def is_address(text):
    import ipaddress
    try:
        ipaddress.ip_network(text, strict=False)
    except ValueError:
        return "That isn't an address. Like: 10.0.0.5 or 10.0.0.0/24"
    return None


def there(text):
    """The path must exist (or be somewhere this person can't look)."""
    path = os.path.expanduser(text)
    if is_path(text):
        return is_path(text)
    if os.path.lexists(path):
        return None
    folder = os.path.dirname(path.rstrip("/")) or "/"
    hidden = not os.access(folder, os.X_OK) and os.geteuid() != 0
    return None if hidden else f"There's nothing called {text}."


def absolute(text):
    return os.path.abspath(os.path.expanduser(text))


def needs_admin(*paths, write=True):
    """Can only an admin change (or read) these? For something new, its folder counts."""
    if os.geteuid() == 0:
        return False
    for p in paths:
        while not os.path.lexists(p) and p != "/":
            p = os.path.dirname(p)
        if not os.access(p, (os.W_OK if write else os.R_OK) | (os.X_OK if os.path.isdir(p) else 0)):
            return True
    return False


def free_path(text):
    return is_path(text) or (f"{text} is already there." if os.path.lexists(os.path.expanduser(text)) else None)


def strong_password(size=18):
    letters = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # without l, 1, O and 0
    return "-".join("".join(secrets.choice(letters) for _ in range(size // 3)) for _ in range(3))


# ---------- the run ----------

def shell(line):
    """How to start a shell line. Plain sh doesn't know pipefail."""
    return ["bash" if "pipefail" in line else "sh", "-c", line]


class Run:
    """One command of a plan. A text goes through the shell, a list is run as it is.

    undo: shell lines that put it back. data: what the command reads (for passwords, so they are
    never on a command line). show: what to show instead, when the command has a secret in it.
    fine: go on when it fails. explain: finds the reason in plain words in what the command said."""

    def __init__(self, cmd, undo=None, data=None, show=None, root=True, fine=False, timeout=900, explain=None):
        self.shell = cmd if isinstance(cmd, str) else shlex.join(cmd)
        self.argv = shell(cmd) if isinstance(cmd, str) else list(cmd)
        self.undo = [undo] if isinstance(undo, str) else list(undo or [])
        self.data, self.root, self.fine, self.timeout, self.explain = data, root, fine, timeout, explain
        self.show = show or self.shell


class Put:
    """Write a settings file. The old one is kept, so it can be put back."""

    def __init__(self, path, text, mode=None, secret=False, root=True):
        self.path, self.text, self.mode, self.secret = path, text, mode, secret
        self.show = f"write {path}"
        self.root, self.fine = root, False


def read(ui, path):
    """A file's text, or None when it isn't there."""
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except OSError:
        code, out = ui.capture(["cat", path], root=True, look=True)
        return out if code == 0 else None


def look(ui, *cmd, root=False, timeout=30, data=None):
    """Ask Linux something that changes nothing. Returns (worked, output)."""
    code, out = ui.capture(list(cmd), root=root, timeout=timeout, look=True, input_text=data)
    return code == 0, out


def preview(ui, plan):
    """What a plan does, for reading before saying yes."""
    out, runs = [], []
    for step in plan:
        if isinstance(step, Put):
            if step.secret:
                runs.append(f"    {'sudo ' if step.root else ''}{step.show}   (with the password in it)")
                continue
            old = read(ui, step.path)
            if old is None:
                out += [f"New file {step.path}:"] + ["+" + ln for ln in step.text.splitlines()[:40]] + [""]
            elif old != step.text:
                out += [f"Changes in {step.path} (- goes, + comes):"]
                out += [ln for ln in difflib.unified_diff(old.splitlines(), step.text.splitlines(), lineterm="", n=1)
                        if not ln.startswith(("---", "+++", "@@"))][:60] + [""]
        else:
            runs.append(f"    {'sudo ' if step.root else ''}{step.show}")
    return out + (["This runs:"] + runs if runs else [])


def carry_out(ui, title, plan, done, lines=(), level=1, name=None, undo_what=None, ask=True, log=None, quiet=False, undoable=True):
    """Show a plan, ask, and run it. True when all of it worked. undoable=False: the undo of the steps
    only counts when a later step fails, like for a program that stops while it is copied.

    When a step fails, the ones before it are taken back and the reason is shown. A step whose
    undo is the same command, like a reload, runs again after everything else is put back."""
    plan = [Run(p) if isinstance(p, (str, list)) else p for p in plan if p]
    for n, step in enumerate(plan):
        if isinstance(step, Run) and ui.blocked(step.argv, [p.shell for p in plan[:n] if isinstance(p, Run)]):
            return False
    if ask or ui.settings.get("always_ask"):
        text = list(lines) + ([""] if lines else []) + preview(ui, plan)
        if undoable and any(isinstance(p, Put) or p.undo for p in plan) and not re.search(r"can't be undone|for good", " ".join(lines)):
            text += ["", "You can undo it afterwards: type undo"]
        if not ui.confirm(title, text, level, name):
            return False
    elif not ui.may_change(title):
        return False
    back, again = [], []
    for n, step in enumerate(plan):
        if not quiet:
            ui.say(f"Working{S['dots']}" + (f" step {n + 1} of {len(plan)}" if len(plan) > 1 else ""))
        if isinstance(step, Put):
            code, out, undo = doctor.write_file(ui, step.path, step.text, step.root, step.mode)
        else:
            undo = step.undo
            if undo == [step.shell]:
                again, undo = [a for a in again if a[0] != step.shell] + [(step.shell, step.root)], []
            code, out = ui.capture(step.argv, root=step.root, input_text=step.data, timeout=step.timeout)
        ui.last_output = out
        if code != 0 and not step.fine:
            for c, root in back[::-1] + (again if back else []):
                ui.capture(shell(c), root=root)
            why = step.explain(out) if isinstance(step, Run) and step.explain else None
            ui.fail(f"{title.rstrip('?')}: that didn't work" + (", so I put things back" if back else ""),
                    (f"{why}\n\n" if why else "") + out or "Linux gave no reason.", step.show)
            return False
        if code == 0:
            back += [(c, step.root) for c in reversed(undo)]
    undo = [c for c, _ in back[::-1] + (again if back else [])] if undoable else []
    note = re.sub(r"[.,]? (Next|First|Then|Now) ?(type)?: .*", "", log or done, flags=re.S)       # what to do next isn't what was done
    history.add(note, "; ".join(("sudo " if p.root else "") + p.show for p in plan), undo=undo or None,
                undo_what=undo_what or f"Take back: {note}", root=any(p.root for p in plan))
    ui.say(done + ("" if done[-1:] in ".!?:" else ".") + (" Type undo to take it back." if undo else ""))
    return True


# ---------- small helpers ----------

def need(ui, package, why, program=None):
    """Make sure a program is there; offer to install it when it isn't."""
    packages = package.split()
    program = program or packages[0]
    if system.have(program) or (program == packages[0] and system.installed(program)):
        packages = [p for p in packages[1:] if not system.installed(p)]           # the program is there, but maybe not its helpers
        if not packages:
            return True
        package = " ".join(packages)
        why = f"{program} is here already, but this job also needs {'this' if len(packages) == 1 else 'these'}."
    if not ui.confirm(f"Install {packages[0]}?", [why, "", f"This runs: sudo apt-get install {package}"], 1):
        return False
    ui.interactive(f"apt-get update -q; apt-get install -y {package}", root=True, wait=False)
    if system.have(program) and (packages[0] == program or system.installed(packages[-1])) or system.installed(packages[0]):
        history.add(f"Installed {package}", f"sudo apt-get install {package}",
                    undo=[f"apt-get remove -y {package}"], undo_what=f"Remove {package}", root=True)
        ui.say(f"{packages[0]} is installed.")
        return True
    ui.fail(f"Couldn't install {packages[0]}", "apt gave an error. Try: check updates, or what's wrong")
    return False


def table(rows, heads=()):
    """Rows of texts as neat columns with headings."""
    rows = [[system.one(str(c)) for c in r] for r in rows]
    if not rows:
        return ""
    lines = rows + [list(heads)]
    wide = [max(len(r[n]) for r in lines if n < len(r)) for n in range(max(map(len, lines)))]

    def line(r):
        return "  ".join(f"{c:<{wide[n]}}" for n, c in enumerate(r)).rstrip()
    return "\n".join(([line(heads), ""] if heads else []) + [line(r) for r in rows])


def lines_of(rows):
    """Rows of texts as lines of equal columns, for a list to pick from."""
    text = table(rows)
    return text.split("\n") if text else []


def menu(ui, title, choices, status="health"):
    """A short list of things to do with something. choices: (text, function without arguments)."""
    i = ui.choose(title, [t for t, _ in choices], status=status)
    if i is not None:
        choices[i][1]()


def people(low=1000):
    """[(name, full name, home, shell)] of real people, sorted by name."""
    import pwd
    return sorted((u.pw_name, u.pw_gecos.split(",")[0], u.pw_dir, u.pw_shell) for u in pwd.getpwall()
                  if (low <= u.pw_uid < 60000 or u.pw_uid >= 100000 and u.pw_uid != 4294967294) and u.pw_name != "nobody")
