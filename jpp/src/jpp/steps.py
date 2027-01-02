"""The careful run of a job, after its questions (form.py) are answered.

Every job in j++ works the same way. One form asks what it needs to know. carry_out() shows
the answers and exactly what will run, asks, runs it, puts everything back when a step fails,
and remembers how to undo it.
"""
import difflib
import functools
import inspect
import os
import re
import shlex
import signal
import sys
import threading
import time

from . import doctor, history, system
from .form import Back, Stop, guided, strong_password  # noqa: F401  (the jobs get them from here)
from .theme import S
from .things import Text, Thing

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
            if target is not None and hasattr(ui, "inner"):
                ui.inner(name, target)
            return fn(ui, target, **said) if takes_all else fn(ui, target)
        ACTIONS[name] = run
        return run
    return keep


# ---------- can this answer be right? Each gives a reason in plain words, or None ----------

def matches(pattern, why):
    return lambda text: None if re.fullmatch(pattern, text) else why


is_person = matches(r"[a-z_][a-z0-9_.-]{0,31}", "Use small letters, numbers, dots and dashes, and start with a letter. Like: anita")
is_group = matches(r"[a-z_][a-z0-9_-]{0,31}", "Use small letters, numbers and dashes, and start with a letter. Like: developers")
is_name = matches(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", "Use letters, numbers, dots and dashes only, without spaces.")
_DOMAIN = re.compile(r"(\*\.)?[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*")
is_path = matches(r"[~/][^\0\n]*", "Give the whole path, starting with /. Like: /srv/reports")
is_email = matches(r"[^@\s]+@[^@\s]+", "That doesn't look like an email address.")
is_url = matches(r"https?://[^\s'\"]+", "Start with http:// or https://")
is_database = matches(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}", "Use letters, numbers, _ and - only.")


def wrong_ip(text):
    """Only numbers and dots, but no address: 300.1.1.1, 10.0.0.1.5 or 99"""
    return bool(re.fullmatch(r"[\d.]+", text)) and not re.fullmatch(r"(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?!$)|$)){4}", text)


def is_domain(text):
    return None if _DOMAIN.fullmatch(text) and not wrong_ip(text) else "That doesn't look like a domain. Like: shop.example.com"


def is_host(text):
    """A name or an address of a server."""
    import ipaddress
    if wrong_ip(text):
        return "That isn't an address: it needs four numbers from 0 to 255. Like: 10.0.0.5"
    if ":" in text:
        try:
            ipaddress.ip_address(text.split("%")[0])
        except ValueError:
            return "That doesn't look like an address. Like: 10.0.0.5 or fd00::5"
        return None
    return None if re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?", text) else "That doesn't look like a name or address. Like: 10.0.0.5 or web1.example.com"


def is_place(text):
    """A server with a port behind it or not: web1, 10.0.0.5:3000, [fd00::5]:3000"""
    m = re.fullmatch(r"\[([^\]]+)\](?::(.*))?|([^:]+)(?::(.*))?", text)
    if not m:
        return is_host(text)
    port = m.group(2) or m.group(4)
    return is_host(m.group(1) or m.group(3)) or (is_port(port) if port is not None or text.endswith(":") else None)


def is_login(text):
    """A login name somewhere else, where other rules count than on this server."""
    return None if re.fullmatch(r"[^\s:\"'\\#]{1,64}", text) else "A login name has no spaces, quotes or colons, and at most 64 letters."


def is_port(text):
    ok = text.isascii() and text.isdigit() and 0 < int(text) < 65536
    return None if ok else "A port is a number from 1 to 65535."


def is_number(low, high):
    return lambda t: None if t.isascii() and t.isdigit() and low <= int(t) <= high else f"Type a number from {low} to {high}."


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
    if path.startswith("/") and os.path.lexists(path):      # also when its name has two lines
        return None
    if is_path(text):
        return is_path(text)
    folder = os.path.dirname(path.rstrip("/")) or "/"
    hidden = not os.access(folder, os.X_OK) and os.geteuid() != 0
    return None if hidden else f"There's nothing called {text}."


def absolute(text):
    return os.path.abspath(os.path.expanduser(text))


def nearest(path):
    """The path itself, or the first folder above it that is there. "" and "notes" too: just going up from those never ends."""
    path = os.path.abspath(path)
    while not os.path.lexists(path):
        path = os.path.dirname(path)
    return path


def needs_admin(*paths, write=True):
    """Can only an admin change (or read) these? For something new, its folder counts."""
    if os.geteuid() == 0:
        return False
    for p in map(nearest, paths):
        if not os.access(p, (os.W_OK if write else os.R_OK) | (os.X_OK if os.path.isdir(p) else 0)):
            return True
    return False


OWN = {"/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/proc", "/sys", "/dev", "/run"}         # and everything in them


def new_folder(text):
    """Can a disk or a shared folder show up here? It has to be a new folder, or an empty one."""
    if not re.fullmatch(r"/[\w./-]+", text):
        return "Give a whole path without spaces, like /data."
    path = os.path.normpath(text)
    if "/" + path.split("/")[1] in OWN or path in ("/", "/var", "/home", "/root", "/tmp", "/opt", "/srv", "/mnt", "/media"):
        return "The server itself uses that folder. Choose a new one, like /data."
    if os.path.lexists(path) and not os.path.isdir(path):
        return f"{text} isn't a folder. Choose a new one, like /data."
    if os.path.ismount(path):
        return "Something is connected there already."
    try:
        with open("/etc/fstab") as f:
            taken = [ln.split()[1].replace("\\040", " ") for ln in f if len(ln.split()) > 1 and not ln.lstrip().startswith("#")]
    except OSError:
        taken = []
    if path in taken:                      # Linux would look for that disk, find none, and say nothing: the files would end up on the system disk
        return "That folder belongs to a disk that isn't connected now (/etc/fstab says so). Choose a new one, like /data2."
    return "That folder isn't empty. Choose a new one." if os.path.isdir(path) and os.access(path, os.R_OK) and os.listdir(path) else None


def free_path(text):
    return is_path(text) or (f"{text} is already there." if os.path.lexists(os.path.expanduser(text)) else None)


# ---------- the run ----------

def shell(line):
    """How to start a shell line. Plain sh doesn't know pipefail."""
    return ["bash" if "pipefail" in line else "sh", "-c", line]


class Run:
    """One command of a plan. A text goes through the shell, a list is run as it is.

    undo: shell lines that put it back. data: what the command reads (for passwords, so they are
    never on a command line). show: what to show instead, when the command has a secret in it.
    fine: go on when it fails. explain: finds the reason in plain words in what the command said.
    again: the undo only makes the program read its settings again, so it comes after all the others."""

    def __init__(self, cmd, undo=None, data=None, show=None, root=True, fine=False, timeout=900, explain=None, again=False):
        self.shell = cmd if isinstance(cmd, str) else shlex.join(cmd)
        self.argv = shell(cmd) if isinstance(cmd, str) else list(cmd)
        self.undo = [undo] if isinstance(undo, str) else list(undo or [])
        self.data, self.root, self.fine, self.timeout, self.explain = data, root, fine, timeout, explain
        self.show = show or self.shell
        self.again = again and bool(self.undo)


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
            return system.saw(path, f.read())
    except FileNotFoundError:
        return system.saw(path, None)
    except OSError:
        code, out = ui.capture(["cat", path], root=True, look=True)
        return system.saw(path, out) if code == 0 else None


def changed(ui, before):
    """The first of these files that isn't any more as it was. before: {path: its mark}"""
    return next((path for path, was in before.items() if system.mark(read(ui, path)) != was), None)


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


def _steps(ui, title, plan, quiet):
    """Run a plan, one step after the other. When one fails, or Ctrl+C stops it, the ones before it are taken back.
    Returns (what takes it back, what has to run again after that, did it fail)."""
    back, again = [], []

    def put_back():
        was = signal.signal(signal.SIGINT, signal.SIG_IGN) if threading.current_thread() is threading.main_thread() else None
        try:
            for c, root in back[::-1] + (again if back else []):
                ui.capture(shell(c), root=root)
        finally:
            if was is not None:
                signal.signal(signal.SIGINT, was)
    for n, step in enumerate(plan):
        if not quiet:
            ui.say(f"Working{S['dots']}" + (f" step {n + 1} of {len(plan)}" if len(plan) > 1 else ""))
        try:
            if isinstance(step, Put):
                code, out, undo = doctor.write_file(ui, step.path, step.text, step.root, step.mode)
            else:
                undo = step.undo
                if undo == [step.shell] or step.again:
                    again, undo = [a for a in again if a[0] != undo[0]] + [(undo[0], step.root)], []
                code, out = ui.capture(step.argv, root=step.root, input_text=step.data, timeout=step.timeout)
        except KeyboardInterrupt:
            if back:
                ui.say(f"Stopped. Putting things back{S['dots']}")
                put_back()
            ui.say("Stopped." + (" Things are back as they were." if back else ""))
            return back, again, True
        ui.last_output = out
        if code != 0 and not step.fine:
            put_back()
            why = step.explain(out) if isinstance(step, Run) and step.explain else None
            if not why and re.search(r"dpkg frontend lock|Could not get lock /var/lib/(dpkg|apt)", out):
                why = "Debian is installing something else right now, like its own updates. Wait a few minutes and try again."
            ui.fail(f"{title.rstrip('?')}: that didn't work" + (", so I put things back" if back else ""),
                    (f"{why}\n\n" if why else "") + out or "Linux gave no reason.", step.show, why=why)
            return back, again, True
        if code == 0:
            back += [(c, step.root) for c in reversed(undo)]
    return back, again, False


def carry_out(ui, title, plan, done, lines=(), level=1, name=None, undo_what=None, ask=True, log=None, quiet=False, undoable=True):
    """Show a plan, ask, and run it. True when all of it worked. undoable=False: the undo of the steps
    only counts when a later step fails, like for a program that stops while it is copied.

    When a step fails, the ones before it are taken back and the reason is shown. A step whose
    undo is the same command, like a reload, runs again after everything else is put back."""
    ui.ready()
    plan = [Run(p) if isinstance(p, (str, list)) else p for p in plan if p]
    for n, step in enumerate(plan):
        if isinstance(step, Run) and ui.blocked(step.argv, [p.shell for p in plan[:n] if isinstance(p, Run)]):
            return False
    before = {p.path: system.SEEN.get(p.path) for p in plan if isinstance(p, Put) and (not p.secret or p.path in system.SEEN)}
    before = {path: was or system.mark(read(ui, path)) for path, was in before.items()}
    if ask or ui.must_ask or ui.settings.get("always_ask"):
        text = list(lines) + ([""] if lines else []) + preview(ui, plan)
        if undoable and any(isinstance(p, Put) or p.undo for p in plan) and not re.search(r"can't be undone|for good", " ".join(lines)):
            text += ["", "You can undo it afterwards: type undo"]
        if not ui.confirm(title, text, level, name):
            return False
    elif not ui.may_change(title):
        return False
    other = changed(ui, before)
    if other:
        system.SEEN.clear()
        ui.say(f"{other} was changed meanwhile, maybe by another admin. Nothing was done, so their change is still there. Please start again.", bad=True)
        return False
    ui.acted()
    begun = time.time()
    with system.to_the_end():
        back, again, failed = _steps(ui, title, plan, quiet)
    if failed:
        return False
    undo = [c for c, _ in back[::-1] + (again if back else [])] if undoable else []
    wrote = {path: system.mark(read(ui, path)) for path in before}
    system.SEEN.clear()
    note = re.sub(r"[.,]? (Next|First|Then|Now) ?(type)?: .*", "", log or done, flags=re.S)       # what to do next isn't what was done
    history.add(note, "; ".join(("sudo " if p.root else "") + p.show for p in plan), undo=undo or None,
                undo_what=undo_what or f"Take back: {note}", root=any(p.root for p in plan), took=round(time.time() - begun, 1), wrote=wrote if undo else None)
    ui.say(done + ("" if done[-1:] in ".!?:" else ".") + (" Type undo to take it back." if undo else ""))
    return True


# ---------- small helpers ----------

def folder(path, mode="755"):
    """The step that makes a folder. Undo takes it away again when it wasn't there before and is empty."""
    gone = []
    p = path.rstrip("/")
    while p and not os.path.lexists(p):
        gone.append(p)
        p = os.path.dirname(p)
    return Run(f"install -d -m {mode} {q(path)}", undo=no_more(*gone) if gone else None)


def no_more(*folders):
    """A shell line that removes these folders, the inner ones first, but only the empty ones."""
    return f"rmdir --ignore-fail-on-non-empty {' '.join(map(q, folders))} 2>/dev/null; true"


def group_gone(group):
    """A shell line for an undo: take a group away that j++ made, when nobody is in it any more."""
    return f"[ -n \"$(getent group {group} | cut -d: -f4)\" ] || groupdel {group} 2>/dev/null; true"


def need(ui, package, why, program=None, lean=False, before=""):
    """Make sure a program is there; offer to install it when it isn't. lean: without what Debian only
    recommends, for programs that would bring a whole desktop along. before: a command that must run first."""
    packages = package.split()
    program = program or packages[0]
    if all(system.installed(p) for p in packages):
        return True
    if system.have(program) or (program == packages[0] and system.installed(program)):
        # The program is there, but maybe not its helpers. Its own package can have another name here, when it isn't from Debian.
        own = None if not packages[0].startswith(program) and any(p.startswith(program + "-") for p in packages) else packages[0]
        packages = [p for p in packages if p != own and not system.installed(p)]
        if not packages:
            return True
        package = " ".join(packages)
        why = f"{program} is here already, but this job also needs {'this' if len(packages) == 1 else 'these'}."
    ui.ready()
    less = "--no-install-recommends " * lean
    if not ui.sure(f"Install {packages[0]}?", [why, "", f"This runs: {before + ' && ' if before else ''}sudo apt-get install {less}{package}"], 1):
        return False
    # j++ asks what it needs itself, so Debian's own questions (blue screens) take their usual answer.
    ui.interactive((before + "; " if before else "") + f"apt-get update -q; DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y {less}{package}", root=True, wait=False)
    if system.have(program) and (packages[0] == program or system.installed(packages[-1])) or system.installed(packages[0]):
        history.add(f"Installed {package}", f"sudo apt-get install {less}{package}",
                    undo=[f"apt-get remove -y {package}"], undo_what=f"Remove {package}", root=True)
        ui.say(f"{packages[0]} is installed.")
        return True
    if not ui.refused:
        ui.fail(f"Couldn't install {packages[0]}", "apt gave an error. Try: check updates, or what's wrong")
    return False


def table(rows, heads=(), of=None):
    """Rows of texts as neat columns with headings. of: what a row is about, for the right mouse button:
    a kind of thing whose name is in the first column, a function that gives a Thing for a row, or a list of them."""
    rows = list(rows)
    whose = of if isinstance(of, list) else [None if of is None else of(r) if callable(of) else Thing(of, str(r[0])) for r in rows]
    rows = [[system.one(str(c)) for c in r] for r in rows]
    if not rows:
        return ""
    lines = rows + [list(heads)]
    wide = [max(len(r[n]) for r in lines if n < len(r)) for n in range(max(map(len, lines)))]

    def line(r):
        return "  ".join(f"{c:<{wide[n]}}" for n, c in enumerate(r)).rstrip()
    text = Text("\n".join(([line(heads), ""] if heads else []) + [line(r) for r in rows]))
    text.things = {n + (2 if heads else 0): t for n, t in enumerate(whose) if t}
    return text


def lines_of(rows):
    """Rows of texts as lines of equal columns, for a list to pick from."""
    text = table(rows)
    return str(text).split("\n") if text else []


def menu(ui, title, choices, status="health", about=None):
    """A short list of things to do with something. choices: (text, function without arguments). about: a Thing."""
    i = ui.choose(title, [t for t, _ in choices], status=status, things=about)
    if i is not None:
        ui.acted()                  # what was picked asks its own questions
        choices[i][1]()


def people(low=1000):
    """[(name, full name, home, shell)] of real people, sorted by name."""
    import pwd
    return sorted((u.pw_name, u.pw_gecos.split(",")[0], u.pw_dir, u.pw_shell) for u in pwd.getpwall()
                  if (low <= u.pw_uid < 60000 or u.pw_uid >= 100000 and u.pw_uid != 4294967294) and u.pw_name != "nobody")
