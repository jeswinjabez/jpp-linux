"""j++: the home screen, the areas, plain-English input and Linux passthrough."""
import contextlib
import curses
import errno
import inspect
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback

from . import __version__, backup, browser, daytime, dbopen, doctor, favorites, files, folders, guard, history, homeboxes, inside, live, lookonly, lookup, match, menus, missing, network, places, query, rights, roles, servers, settings, spec, system, tables, theme, watch
from . import (actions, apache, appmore, appshop, balance, ca, chores, cicd, containers, crypt, databases, dbcluster, dbcopy, dbguard, dblook, dbmove, dbsafe, dbserver, dbsettings, desktop, directory, filetools, firmware, fwmore, iscsi, jobs, kernel, kube, kubemore, ldapserver, limits, liveview, locks, loghost,
               machines, mailserver, monitor, netmore, netserver, nettools, otherdb, own, people, power, printers, quotas, registry, router, safe, security, shares, sitemore, sitetools, standby, storage, swarm, sync, systems, textjobs,
               upkeep, upmore, vault, virus, vpn, webapps, websites, whole, wifi, windomain)  # noqa: F401 (their jobs)
from .mine import load as load_settings, save as save_settings
from .steps import ACTIONS, Back, Stop
from .report import redact
from .theme import S, asc
from .trail import Trail, quote
from .window import Window
from .things import Again, Thing
from .ui import LETTERS, SETTINGS as SETTINGS_PLACE, Here, Item, Place, Screen, Ui, clean

apache.join()

FULLSCREEN = {"top", "htop", "btop", "nano", "vi", "vim", "nvim", "less", "more", "man", "ssh",
              "tmux", "screen", "mc", "watch", "emacs"}
SHELLS = {"bash", "sh", "zsh", "python3"}       # alone they wait for more; with a file or -c they say something and end


def own_screen(words):
    """Does this command use the whole terminal by itself? Then there is nothing to read after it."""
    words = words[1:] if words[:1] == ["sudo"] and len(words) > 1 else words
    first = os.path.basename(words[0]) if words else ""
    return first in FULLSCREEN or first in SHELLS and all(w in ("-i", "-l", "-q", "--login") for w in words[1:])


def option_items(options, more=()):
    """Options as numbered cards: 1 to 8 are the common jobs, 9 is More. More than fit go to More too."""
    more = list(more)
    if len(options) + (1 if more else 0) > 9:
        options, more = options[:8], list(options[8:]) + more
    items = [Item(i + 1, o["label"], o["desc"], "option", o) for i, o in enumerate(options)]
    if more:
        items.append(Item(9, "More", " \u00b7 ".join(m["label"] for m in more), "more", more))
    return items


# What programs say when somebody without admin rights uses them, and how j++ says it.
NO_RIGHTS = re.compile(r"(?i)permission denied|\(13: |operation not permitted|must be (?:run as )?root|are you root|superuser|not in the sudoers|access denied|only root|insufficient permissions")
NOT_READ = re.compile(r"(?m)^(?:cat|tail|head|grep|zcat|zgrep|gzip|find|ls|du|stat|sed|awk|sort|wc): .*: Permission denied$\n?")
JOURNAL_HINT = re.compile(r"(?m)^Hint: You are currently not seeing messages from other users.*\n?(?:^\s+.*\n?)*")
NOTHING = re.compile(r"(?:No|Nobody|Nothing|None) ")          # not true when j++ wasn't allowed to look
ONLY_ADMINS = "Only an admin can see or do this, and you have no admin rights on this server. An admin can give them to you."


class MachineFacts(guard.Facts):
    """What the lock-out guard needs to know, asked from this machine only when needed."""

    def __init__(self, ui, before=()):
        self.ui = ui
        self.planned = [c for c in before if re.match(r"ufw (allow|limit) ", c)]
        self.ssh_ports = system.ssh_ports()
        self.client_ip = system.client_ip()
        self.ssh_installed = system.have("sshd")

    def client_card(self):
        if not self.client_ip:
            return None
        m = re.search(r" dev (\S+)", system.run(["ip", "-o", "route", "get", self.client_ip])[1])
        return m.group(1) if m else None

    def _ask(self, *cmd):
        code, out = self.ui.capture(list(cmd), root=True)
        return out.splitlines() if code == 0 else None

    def admins(self):
        """Admins who can really get in: with a password, or with a login key and a sudo that
        asks for none. A cloud server often has an extra admin account nobody can use."""
        names = system.admins()
        return {n for n in names if self._gets_in(n)} or names

    def _gets_in(self, name):
        code, out = self.ui.capture(["passwd", "-S", name], root=True)
        if code == 0 and out.split()[1:2] in (["P"], ["PS"]):
            return True
        code, rights = self.ui.capture(["sudo", "-l", "-U", name], root=True)
        if code != 0 or "NOPASSWD" not in rights:
            return False
        keys = os.path.join(os.path.expanduser(f"~{name}"), ".ssh/authorized_keys")
        return self.ui.capture(["test", "-s", keys], root=True)[0] == 0

    def ufw_rules(self):
        rules = self._ask("ufw", "show", "added")
        return rules + self.planned if rules is not None else self.planned or None

    def ufw_off(self):
        return any(r.strip().lower() == "status: inactive" for r in self._ask("ufw", "status") or [])

    def ufw_numbered(self, number):
        rows = self._ask("ufw", "status", "numbered") or []
        return next((r for r in rows if re.match(rf"\[\s*{number}\]", r)), "")

    def iptables_input(self):
        code, out = self.ui.capture(["iptables", "-S", "INPUT"], root=True)
        return out.splitlines() if code == 0 else None


def meaning(code):
    """An exit code in plain words."""
    return {126: "it's there, but it isn't a program that can run", 127: "Linux doesn't know this command. Is it installed?",
            130: "stopped with Ctrl+C", 137: "it was closed by force, perhaps because memory was full",
            124: "it took too long", 139: "the program crashed", 141: "stopped"}.get(
                code, "it was closed" if code > 128 or code < 0 else f"it reported a problem (code {code})")


def understood(fn, said):
    """What a sentence told, without what this job never asks for."""
    takes = inspect.signature(fn).parameters
    return said if any(p.kind is p.VAR_KEYWORD for p in takes.values()) else {k: v for k, v in said.items() if k in takes}


class App(Ui):
    reborn = ""                         # what to say when a newer j++ takes over

    def __init__(self, scr, terminal=None):
        super().__init__(scr)
        self.settings = load_settings()
        self.terminal = terminal or theme.Terminal()
        self.window_size = Window(False)
        self.dress()
        self.mouse = self.settings.get("mouse", True)
        self.health_cache, self.health_time = None, 0
        self.lock = lookonly.Lock()
        self.live = live.Live()
        self.now = settings.Now()       # what the cards in Settings say
        self.clip = None                # (mode, path) from Ctrl+C or Ctrl+X in a folder
        self.warned = None              # a lock-out warning already answered with yes
        self.changed = False
        self.refused = None             # why the last command wasn't even tried
        self.told = {}                  # what this job was told: the names from a sentence, or of what the right-click menu is about
        self.typed = self.whole = ""    # the sentence that started a job without the names in it, and all of it, or "" for one from a list
        self.running = None             # the job that runs now
        self.typed_in = None            # (area, screen) of a list or page that something was typed in
        self.must_ask = False           # this job comes from a menu that says it asks first
        self.renewed = False            # a list was made again, because a job from its menu changed something
        self.aimed = None               # the card of the last click, for a double click
        self.last_key = time.monotonic()
        self.trail = Trail(self)        # the Linux commands of what is done from here on, for the Linux shell
        history.heard = self.trail.heard
        self.starting = (None, None)    # the job that run_action starts, and what it is about
        self._role, self._sudo, self.no_admin = None, None, False
        self.stack = [self.home()]
        os.environ["JPP_RUNNING"] = "1"
        self.setup_curses()
        self.live.start()
        daytime.start()

    # ---------- status ----------
    def health(self, force=False):
        if force or self.health_cache is None:
            self.health_cache = watch.health()
            self.health_time = time.time()
        elif time.time() - self.health_time > 20:           # look again, but don't let the screen wait for it
            self.health_time = time.time()
            threading.Thread(target=self.look_again, args=(self.health_cache,), daemon=True).start()
        return self.health_cache

    def look_again(self, before):
        found = watch.health()
        watch.began(found[1])                               # so that the page of alerts knows since when
        if self.health_cache is before:                     # a job may have changed something in the meantime
            self.health_cache = found

    def health_line(self):
        m = self.live.pulse.viewed
        if not m.here and len(self.stack) == 1:                 # the boxes are about another server
            if m.state != "on":
                return f"{m.name}: {m.why}" if m.state == "away" else asc(f"Connecting to {m.name}\u2026"), "bad" if m.state == "away" else "plain"
            wrong = m.alerts()
            return (f"{m.name}: {wrong[0]}" + (f" (+{len(wrong) - 1} more)" if len(wrong) > 1 else ""), "bad") if wrong else ("", "ok")
        ok, problems, disk, mem = self.health()
        if ok:
            return f"{socket.gethostname()} \u00b7 up {system.uptime()}", "ok"
        loud = watch.loud(problems)
        first = loud or problems
        more = f" (+{len(first) - 1} more)" if len(first) > 1 else ""
        return ("" if loud else "Seen: ") + first[0]["text"] + more, "bad" if loud else "warn"

    def alerts(self):
        """How many things are wrong on the server that is shown. What somebody has seen already doesn't count."""
        m = self.live.pulse.viewed
        return len(m.alerts()) if not m.here and len(self.stack) == 1 else len(watch.loud(self.health()[1]))

    def shown_server(self):
        return self.live.pulse.viewed.name

    def meters(self):
        here, (_, _, disk, mem) = self.live.pulse.here, self.health()
        return [("Disk", disk), ("Memory", mem if here.mem is None else here.mem), ("CPU", here.cpu)]

    def status_base(self, status):
        """"health", the name of an area, or a ready list of (text, mood)."""
        if isinstance(status, list):
            return status
        health = self.health_line()
        count = self.live.counts.get(status) if status != "health" else None
        if status == settings.NAME and health[1] == "ok":
            found = self.now.get("System")
            return [(" \u00b7 ".join([socket.gethostname(), *(found[0][0].split(", ") if found else [])]), "ok")]
        if not count or status == "Keep it running" and health[1] != "ok":
            return [health]
        rows = [(count.long, {"red": "bad", "yellow": "warn"}.get(count.tone, "ok"))]
        return [health] + rows if health[1] == "bad" else rows       # an alert comes first

    def badge(self):
        if not self.lock.on:
            return ""
        return "LOOK ONLY" if self.lock.locked else f"UNLOCKED {self.lock.minutes_left()} min"

    def card_line(self, item):
        if self.stack[-1].crumbs[1:2] == [settings.NAME]:        # how it is set now
            found = self.now.get(item.data["action"] if item.kind == "option" else item.title)
            return found
        if item.kind != "area":
            return None
        count = self.live.counts.get(item.data["name"])
        return (count.card, count.tone) if count else (["\u2026"], "faint")

    def all_actions(self, here="", screen=""):
        """A: everything j++ can do, in plain words, grouped by area. Picking one starts it. Inside an area it is only
        about the window that is open.
        here, screen: the area and screen to start at, for the last line of a menu."""
        scr = self.stack[-1]
        it = scr.items[scr.sel]
        if not here and (favorites.is_open(self) or it.kind == "favorites"):
            favorites.actions(self)
            return
        only = (here, "") if here else self.window()
        if not here and not only[0]:
            here = it.title if it.kind == "area" else ""
        rows, heads, start = [], {}, None
        for area, name, o in spec.every():
            if only[0] and (not spec.belongs(area, only[0]) or only[1] and (area["name"], name) != only):
                continue
            if not rows or rows[-1][0] is not area:
                heads[len(rows)] = f"{area['inside']} \u203a {area['name']}" if area["inside"] else area["name"]
            if area["name"] == here and (start is None or name == screen and rows[start][1] != screen):
                start = len(rows)
            rows.append((area, name, o))
        long, wide = max(len(o["label"]) for _, _, o in rows), max(len(n) for _, n, _ in rows)
        self.pick("Actions", [f"{o['label']:<{long}}  {name:<{wide}}  {o['desc']}" for _, name, o in rows], [lambda a=o["action"]: self.run_action(a) for _, _, o in rows],
                  f"{len({o['action'] for _, _, o in rows})} jobs in {only[1] or only[0]}" if only[0] else f"{len(spec.JOBS)} jobs", heads=heads, start=start or 0, things=[Thing("job", o["action"]) for _, _, o in rows])

    def pick(self, title, lines, does, note="", start=0, once=False, **more):
        """A list to start something from, like what a search found. Afterwards the list is there again, with what the job
        said above it, so nothing is lost when a job has nothing to show yet. Esc goes back. once: the list closes when a job
        has changed something, so that Enter doesn't do it a second time."""
        while True:
            i = self.choose(title, lines, start=start, status=[(note, "plain")], **more)
            if i is None:
                if not self.pending:
                    self.msg, self.details = "", None               # it was read above the list
                return
            start, before, deep = i, self.stack, len(self.stack)
            self.msg, self.details, self.changed = "", None, False
            does[i]()
            if once and self.changed and self.msg and not self.msg_bad:
                return
            if self.pending or self.stack is not before or len(before) != deep:        # on to something else, or to another screen
                return

    # ---------- how j++ looks ----------
    def dress(self):
        """Use the corners and colours that were chosen for this kind of terminal."""
        kind = self.terminal.kind
        look = self.settings.get("look", {}).get(kind, {})
        nested = os.environ.get("TERM", "").startswith(("tmux", "screen"))      # tmux hides what is around it
        usual = "square" if kind in ("putty", "windows", "linux") or nested else "round"
        theme.characters("plain" if not self.terminal.utf8 else look.get("corners", usual), look.get("fine", self.terminal.dots))
        self.simple = look.get("simple", False)

    def begin_again(self, text):
        """Leave, and open the j++ that is installed now (after an update)."""
        self.reborn = text
        raise SystemExit(0)

    def pick_look(self):
        """Three boxes and two kinds of dots to compare. Only the person at the screen can see which one is drawn well."""
        while True:
            samples = []
            for n, (name, glyphs) in enumerate((("Round", theme.ROUND), ("Square", theme.SQUARE), ("Plain", theme.ASCII))):
                line, side = ("-", "|") if name == "Plain" else ("\u2500", "\u2502")
                samples.append([glyphs["tl"] + line * 12 + glyphs["tr"], f"{side} {n + 1}  {name:<7} {side}",
                                glyphs["bl"] + line * 12 + glyphs["br"]])
            rows = [[("Which box has neat corners and closed lines on your screen?", self.at("text", bold=True))], []]
            rows += [[("   ".join(s[n] for s in samples), self.at("orange"))] for n in range(3)]
            fine, grows = theme.fine_dots(), self.settings.get("window", True)
            for on, sign, what, more in ((not self.simple, "4", "All colours", ""), (self.simple, "5", "Simple colours", "if the screen looks wrong"),
                                         (fine, "6", "Small dots", "if you see dots here, and no empty boxes:  \u28e0\u28fe\u28f7\u28c4 \u28ce\u28f1 \u28ff\u28ff\u28ff"), (not fine, "7", "Big dots", "work with every font:  .::. ::::"),
                                         (grows, "8", "Big window", "it grows when j++ opens"), (not grows, "9", "Same window", "it stays as it is")):
                rows += [[]] if sign in "468" else []
                rows.append([(f"{sign}  {what:<15}", self.at("orange" if on else "soft")), (more, self.at("faint"))])
            self.frame(["j++", "Theme"], rows, "", [("Set how j++ looks in this window", "plain")],
                       keys=[("1", "round"), ("2", "square"), ("3", "plain"), ("4 5", "colours"), ("6 7", "dots"), ("8 9", "window"), ("Esc", "keep it")])
            k, _, _ = self._mouse_key(self.getkey())
            if k in ("place", "esc", "enter", "^c"):
                return
            if len(k) == 1 and k in "123456789":
                look = self.settings.setdefault("look", {}).setdefault(self.terminal.kind, {})
                if k in "123":
                    look["corners"] = ("round", "square", "plain")[int(k) - 1]
                elif k in "45":
                    look["simple"] = k == "5"
                elif k in "67":
                    look["fine"] = k == "6"
                else:
                    self.settings["window"] = self.window_size.on = k == "8"
                    self.window_size.grow() if k == "8" else self.window_size.back()
                save_settings(self.settings)
                self.dress()
                self.start_colours()
                self.say("This is how j++ looks here from now on.")
                if k in "123":
                    return

    # ---------- screens ----------
    def home(self):
        """Seven boxes, and what this person pinned as the eighth."""
        items = [Item(n, a["name"], a["items"], "area", a) for n, a in enumerate(spec.BOXES, 1)]
        scr = Screen(["j++"], "", items + [Item(len(items) + 1, favorites.NAME, favorites.line(self), "favorites")])
        scr.marked = False
        return scr

    def content(self, scr, w, room):
        return homeboxes.screen(self, scr, w, room) if len(self.stack) == 1 else folders.screen(self, scr, w) if scr.tiles else super().content(scr, w, room)

    def area_screen(self, a):
        """The cards of a box or a topic. A topic in a box is an area with screens of its own."""
        items = [Item(i, c["name"], c["items"], "area", c) if "subs" in c else Item(i, c["name"], c["items"], "option", c["options"][0]) if c.get("direct") else
                 Item(i, c["name"], c["items"], "sub", (a, c)) for i, c in enumerate(a["cards"], 1)]
        if a["more"]:
            items.append(Item(max(9, len(items) + 1), "More", " \u00b7 ".join(m["label"] for m in a["more"]), "more", a["more"]))
        return Screen(["j++"] + [n for n in (a["inside"], a["name"]) if n], "", items, status=a["name"])

    def sub_screen(self, a, sub):
        if sub["name"] == "Logs":
            return self.logs_screen(a, sub)
        return Screen(["j++"] + [n for n in (a["inside"], a["name"], sub["name"]) if n], "", option_items(sub["options"], sub["more"]),
                      status=a["name"])

    def logs_screen(self, a, sub):
        """The folders where logs are saved, and what j++ can do with logs, all as small boxes like in a folder."""
        found = []
        for path, what in places.log_folders():
            it = Item(None, path.replace(os.path.expanduser("~"), "~", 1), what, "call", lambda path=path: places.open_log_folder(self, path))
            it.look, it.group = "folder", "Folders with logs"
            found.append(it)
        for it in option_items(sub["options"], sub["more"]):
            job = it.data["action"] if it.kind == "option" else ""
            it.look, it.group = {"logs.live": "live", "logs.search": "find", "report.create": "job", "": "other"}.get(job, "text"), "Look at the logs"
            found.append(it)
        scr = Screen(["j++", a["name"], sub["name"]], "", found, status=a["name"])
        scr.tiles = True
        return scr

    def more_screen(self, scr, more):
        return Screen(scr.crumbs + ["More"], "", option_items(more), status=scr.status)

    def go_place(self, place):
        """Open a place from where somebody is. Back then leads to exactly the screen they came from, like the home screen."""
        to = self.way_to(place)[-1]
        known = next((n for n, scr in enumerate(self.stack) if scr.crumbs == to.crumbs), None)
        self.stack = self.stack[:known + 1] if known is not None else [*self.stack, to]

    def way_to(self, place):
        """All screens from the home screen to a place, like "go:Websites/Sites"."""
        area, sub, _ = match.SCREENS[place]
        above = [self.area_screen(spec.BY_NAME[area["inside"]])] if area["inside"] else []
        return [self.stack[0]] + above + [self.area_screen(area)] + ([self.sub_screen(area, sub)] if sub and not sub.get("direct") else [])

    def show(self, screen):
        self.stack.append(screen)
        self.draw()

    # ---------- leaving the screen for real programs ----------
    def leave(self):
        self.set_mouse(False)
        curses.def_prog_mode()
        curses.endwin()

    def come_back(self):
        curses.reset_prog_mode()
        self.set_mouse(self.mouse)
        self.scr.clear()
        self.health_cache = None
        self.live.refresh()
        self.draw()
        self.plain_keypad()

    def in_terminal(self, cmd, env=None):
        """Run a program that uses the whole terminal. Ctrl+C stops it, not j++."""
        old = signal.signal(signal.SIGINT, lambda *a: None)     # the program itself gets the default back
        try:
            return subprocess.Popen(cmd, env=env).wait()
        except OSError as e:
            print(e)
            return 1
        finally:
            signal.signal(signal.SIGINT, old)

    def press_enter(self, text):
        old = signal.signal(signal.SIGINT, lambda *a: None)
        try:
            input(text)
        except (EOFError, KeyboardInterrupt):
            pass
        signal.signal(signal.SIGINT, old)

    # ---------- admin rights and safety ----------
    def can_admin(self):
        """Could this person get admin rights, or at least the rights of an operator?"""
        if os.geteuid() == 0:
            return True
        if not system.have("sudo"):
            return False
        if system.me() in system.admins() or self.role() in ("admin", "operator"):
            return True
        if self._sudo is None:              # a rule of its own in the sudo files; asked once, because sudo logs a "no"
            self._sudo = subprocess.run(["sudo", "-n", "true"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0
        return self._sudo

    def nothing(self, text):
        """Nothing was found. Without admin rights that may only mean that j++ couldn't look."""
        text = self.unseen(text)
        self.say(text, bad=text == ONLY_ADMINS)

    def unseen(self, text):
        return text if os.geteuid() == 0 or self.can_admin() else ONLY_ADMINS

    def can_look(self):
        """Is it possible to look at what only admins may see, without asking for the password?"""
        return os.geteuid() == 0 or system.have("sudo") and not self.no_admin and subprocess.run(["sudo", "-n", "-v"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0

    def role(self):
        """The j++ role of this person: "admin", "operator", "viewer" or "" when none was given."""
        if self._role is None:
            self._role = roles.mine()
        return self._role

    def reason(self, line):
        """What the admin password is for: the question that was answered with yes, or else the command."""
        return f"for: {self.purpose}" if self.purpose[:1].isupper() else f"to run: {line[:60]}{'...' * (len(line) > 60)}"

    def ensure_root(self, why="", cmd=None):
        if os.geteuid() == 0:
            return True
        if not system.have("sudo"):
            self.say("This needs admin rights and sudo isn't installed. Log in as root, "
                     "or install sudo.", bad=True)
            return False
        if not self.can_admin():
            self.say(f"This needs admin rights, and {system.me()} isn't an admin here.", bad=True)
            return False
        limited = self.role() == "operator" and system.me() not in system.admins()
        # An account that never needs a password is asked for one by "sudo -v" all the same, when its group has another rule.
        if all(subprocess.run(["sudo", "-n", how], capture_output=True, stdin=subprocess.DEVNULL).returncode for how in ("-v", "true")):
            self.leave()
            print("\nj++ needs your password for admin rights" + (f" ({why})" if why else "") + ".")
            ok = subprocess.run(["sudo", "-v"]).returncode == 0
            self.come_back()
            if not ok:
                self.no_admin = True
                self.say("No admin rights, so nothing was run.", bad=True)
                return False
        if limited and cmd and subprocess.run(["sudo", "-n", "-l", "--"] + cmd, capture_output=True,
                                              stdin=subprocess.DEVNULL).returncode != 0:
            self.say("Your role is operator: you can start, stop and restart services and read logs. "
                     "This needs an admin.", bad=True)
            return False
        return True

    def may_change(self, what=""):
        """In look-only mode, ask for the admin password before a change. True to go ahead."""
        if self.role() == "viewer":
            self.say("Your role is viewer: you can look at everything, but not change it.", bad=True)
            return False
        if not self.lock.locked:
            return True
        if not lookonly.ask_password(self, what or "a change"):
            return False
        self.lock.open()
        return True

    def blocked(self, command, before=()):
        """Would this lock everybody out? Then say why and return True. For use before asking.
        before: the commands of the same plan that run earlier."""
        verdict = guard.lockout(command, MachineFacts(self, before))
        if verdict and verdict[0] == guard.REFUSE:
            self.refused = verdict[1]
            self.say(verdict[1], bad=True)
            return True
        return False

    def allowed(self, command):
        """The one gate every command goes through. Returns (go ahead, reason if not)."""
        if guard.read_only(command):
            return True, ""
        if self.role() == "viewer":
            return False, "Your role is viewer: you can look at everything, but not change it."
        self.changed = True             # so the status box and the counts look again
        if self.lock.locked:
            if not self.may_change(command if isinstance(command, str) else shlex.join(command)):
                return False, self.msg or "Look-only mode is on, so nothing was changed."
        verdict = guard.lockout(command, MachineFacts(self))
        if verdict and verdict[0] == guard.REFUSE:
            return False, verdict[1]
        if verdict and verdict[1] != self.warned:
            if not self.confirm("this can lock you out", [verdict[1], "", "It runs:", "", "    " + (
                    command if isinstance(command, str) else shlex.join(command))], 2, "yes"):
                return False, "Stopped. Nothing was changed."
            self.warned = verdict[1]
        return True, ""

    def say(self, text, bad=False):
        if self.refused == ONLY_ADMINS and NOTHING.match(text):        # "No failed logins" is wrong when j++ couldn't look
            text, bad = ONLY_ADMINS, True
        super().say(text, bad)

    def capture(self, cmd, root=False, input_text=None, timeout=60, look=False):
        """Run a command and return (code, output). root=True runs it with admin rights.
        look=True: j++ itself knows that this only reads something."""
        cmd, asked, self.refused = list(cmd), list(cmd), None
        look = look or guard.read_only(cmd)
        ok, reason = (True, "") if look else self.allowed(cmd)
        if not ok:
            self.refused = reason
            return 1, reason
        short = False                   # looking without the rights for it
        if root and os.geteuid() != 0:
            if look and (not self.can_admin() or self.role() == "operator" and system.me() not in system.admins()
                         and subprocess.run(["sudo", "-n", "-l", "--"] + cmd, capture_output=True,
                                            stdin=subprocess.DEVNULL).returncode != 0):
                short = True    # looking around without admin rights: show what Linux lets them see
            elif look and self.no_admin or not self.ensure_root("to look at something only admins may see" if look else self.reason(shlex.join(cmd)), cmd):
                self.refused = self.msg or "Admin rights weren't given, so nothing was run."
                return 1, self.refused
            else:
                cmd = ["sudo", "-n"] + cmd
        if not look and not self.wait_for_apt(cmd, lambda text: (self.say(text), self.draw())):
            return 130, "Stopped."
        if not look and not self.finish_apt(cmd):
            return 1, self.refused
        self.trail.ran(asked, root and not short, look, input_text)
        with contextlib.nullcontext() if look else system.to_the_end():
            code, out = system.run(cmd, timeout=timeout, input_text=input_text)
        if short and "journalctl" in cmd:                       # they see only their own part of the log, and "nothing" would be wrong
            out = JOURNAL_HINT.sub("", out).replace("-- No entries --", "").strip("\n")
            if not out.strip() and not system.reads_logs():
                self.refused = ONLY_ADMINS
                return 1, ONLY_ADMINS
        if code == 0 and short and NOT_READ.search(out):        # something behind it, like "| tail", hid the error
            out = NOT_READ.sub("", out).strip("\n")
            if not out.strip():
                self.refused = ONLY_ADMINS
                return 1, ONLY_ADMINS
        if code != 0 and short and NO_RIGHTS.search(out):
            rest = "\n".join(ln for ln in out.splitlines() if not NO_RIGHTS.search(ln))
            self.refused = ONLY_ADMINS
            return code, rest or ONLY_ADMINS
        if not look:
            system.SEEN.clear()             # what it changed isn't somebody else's change
        if code != 0 and not look:
            often = system.started_too_often(" ".join(cmd))
            if often:                   # systemd refuses a service that started 5 times in 10 seconds
                system.run((["sudo", "-n"] if cmd[0] == "sudo" else []) + ["systemctl", "reset-failed", *often])
                # "try-" does nothing for a service that is down, and this one is down only because it was refused
                again = [re.sub(r"\bsystemctl ((?:--?\S+ )*)try-(?:reload-or-)?restart\b", r"systemctl \1restart", c) if " " in c else {"try-restart": "restart", "try-reload-or-restart": "restart"}.get(c, c) for c in cmd]
                code, out = system.run(again, timeout=timeout, input_text=input_text)
        return code, out

    def finish_apt(self, cmd):
        """An installation was cut off halfway before, and until that is finished apt refuses everything. Offers to finish it first.
        False when it isn't wanted or didn't work."""
        line = cmd if isinstance(cmd, str) else " ".join(cmd)
        if not system.uses_apt(cmd) or "--configure" in line or not system.apt_cut_off():
            return True
        if not self.confirm("Repair the packages first?", ["Installing or updating software was cut off halfway before. Until that is finished, nothing else can be installed or removed.", "",
                                                          "This runs: sudo dpkg --configure -a", "", "Then j++ goes on with what you wanted."], 1):
            self.refused = "An installation was cut off halfway before, so nothing was done. To finish it, type: what's wrong"
            return False
        self.say("Finishing the installation that was cut off...")
        fix = ["env", "DEBIAN_FRONTEND=noninteractive", "dpkg", "--force-confold", "--configure", "-a"]
        with system.to_the_end():
            code, out = system.run((["sudo", "-n"] if os.geteuid() else []) + fix, timeout=1800)
        if system.apt_cut_off():
            self.refused = "The installation that was cut off can't be finished: " + ((out.strip().splitlines() or ["no reason given"])[-1]) + " Type: what's wrong"
            return False
        history.add("Finished an installation that was cut off", "sudo dpkg --configure -a", root=True)
        return True

    def wait_for_apt(self, cmd, tell, longest=900):
        """Debian installs its own updates every day, and soon after the server starts. A second apt gives up at once then, so
        j++ waits until it is done. False when somebody pressed Ctrl+C."""
        if not system.uses_apt(cmd):
            return True
        end, told = time.monotonic() + longest, False
        try:
            while system.apt_busy() and time.monotonic() < end:
                if not told:
                    tell("Debian is installing or checking updates by itself right now. j++ waits until that is done, and then goes on. Ctrl+C stops the waiting.")
                    told = True
                time.sleep(1)
        except KeyboardInterrupt:
            return False
        return True

    def interactive(self, cmd, root=False, wait=True, note=""):
        self.refused = None
        ok, reason = self.allowed(cmd)
        if not ok:
            self.refused = reason
            self.say(reason, bad=True)
            return 1
        shown, full = cmd, ["sh", "-c", cmd]
        if root and os.geteuid() != 0 and not (guard.read_only(cmd) and not self.can_admin()):
            if not self.ensure_root(self.reason(cmd), full):
                return 1
            shown, full = "sudo " + cmd, ["sudo"] + full
        if not self.finish_apt(cmd):
            self.say(self.refused, bad=True)
            return 1
        self.trail.ran(cmd, root)
        self.leave()
        print(f"\n$ {shown}")
        if note:
            print(note)
        code = self.in_terminal(full) if self.wait_for_apt(cmd, print) else 130
        system.SEEN.clear()
        if wait:
            self.press_enter("\nPress Enter to go back to j++ ")
        self.come_back()
        return code

    # ---------- doing things ----------
    def open_item(self, idx):
        scr = self.stack[-1]
        if idx is None or idx >= len(scr.items):
            return
        it = scr.items[idx]
        if it.kind == "status":
            if self.details:
                self.show_details()
            else:
                self.show_health()
            return
        self.msg, self.details = "", None
        far = self.live.pulse.viewed
        if len(self.stack) == 1 and not far.here and it.title != "Machines" and it.kind != "favorites":      # the jobs of j++ work on this server
            servers.work_there(self, far, it.title)
            return
        if it.kind == "area":
            self.stack.append(self.area_screen(it.data))
        elif it.kind == "sub":
            self.stack.append(self.sub_screen(*it.data))
        elif it.kind == "favorites":
            self.stack.append(favorites.screen(self))
        elif it.kind == "pin" and it.data in match.SCREENS:     # Esc comes back to Favorites
            self.go_place(it.data)
        elif it.kind == "pin":
            self.run_action(it.data)
        elif it.kind == "more":
            self.stack.append(self.more_screen(scr, it.data))
        elif it.kind == "option":
            self.run_option(it.data)
        elif it.kind == "action":
            self.run_action(*it.data)
        elif it.kind == "call":
            self.safely(it.data)
        elif it.kind == "add":
            favorites.look_for(self)

    def show_health(self):
        self.run_action("alerts.current")

    def run_option(self, o):
        self.run_action(o["action"])

    # ---------- the menu of the right mouse button ----------
    def context(self, thing, title="", at=0):
        """What can be done with this thing, or on this screen when there is nothing under the mouse.
        title, at: the list or page it is on and the line there, to go on where it was. No title: it
        looks again by itself."""
        if thing:
            name, entries = menus.head(thing), menus.jobs_for(self, thing)
            area, screen = menus.PLACE.get(thing.name, ("", "")) if thing.kind == "job" else menus.AREA[thing.kind]
            if not area:
                _, _, area, screen = menus.screen_jobs(self)
        else:
            name, entries, area, screen = menus.screen_jobs(self)
        if title and self.running in menus.LIVE and thing in (None, self.about):
            entries = [menus.Entry("Refresh", lambda ui: setattr(ui, "changed", True)), *entries]
        if not self.running and thing and thing.kind == "card" and thing.item.kind == "area":
            area, screen = thing.item.data["name"], ""
        i = self.popup(*self.pointer, name, [(e.label, "") for e in entries] + [(f"More jobs{S['dots']}", "")])
        if i is None:
            return
        self.meanwhile(lambda: entries[i].start(self, thing) if i < len(entries) else self.all_actions(area, screen), title, at)

    def open_thing(self, thing, title="", at=0):
        does = menus.OPENS.get(thing.kind)
        if not does:
            self.context(thing, title, at)
        else:
            self.meanwhile(lambda: does(self, thing) if callable(does) else self.run_action(does, thing.name), title, at)

    def meanwhile(self, fn, title="", at=0):
        """Do another job while a list or page is open. When it changed something, the list is made again."""
        before = self.form, self.walk, self.purpose, self.typed, self.whole, self.warned, self.changed, self.renewed, self.running
        was, deep = self.stack, len(self.stack)
        self.form = self.walk = None
        self.msg, self.details, self.typed, self.whole = "", None, "", ""
        self.safely(fn)
        if not self.pending and (self.stack is not was or len(was) > deep):
            self.pending = Here()
        now = self.changed
        self.form, self.walk, self.purpose, self.typed, self.whole, self.warned, self.changed, self.renewed, self.running = before
        if now and title and self.running and not self.changed and not (self.form and self.form.acted) and not self.pending:
            self.after = title, at, self.msg, self.msg_bad, self.details
            self.refill = self.form and (self.form.title, self.form.answers)
            self.renewed = True
            raise Again                 # nothing was changed on the way to this list, so it can be made again
        self.changed = self.changed or now

    def run_action(self, action_id, target=None, said=None):
        """Start a job. said: what the typed sentence told already, or None when it came from a list."""
        if said is None:
            self.typed = self.whole = ""
        for name in {str(v) for v in (said or {}).values()}:        # "give reader1 access" doesn't say "read"
            self.typed = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", self.typed, count=1)
        if action_id in match.SCREENS and (match.SCREENS[action_id][1] or {}).get("direct"):
            self.run_action(match.SCREENS[action_id][1]["options"][0]["action"])
        elif action_id in match.SCREENS:
            self.go_place(action_id)
        else:
            before, self.running, told, self.told = self.running, action_id, self.told, said or {}
            self.starting = action_id, target
            self.safely(lambda: ACTIONS[action_id](self, target, **understood(ACTIONS[action_id], said or {})))
            self.running, self.told = before, told
            if self.pending and not self.typed_in and action_id in menus.PLACE:         # typed on a list or page of this job
                self.typed_in = menus.PLACE[action_id]

    def safely(self, fn):
        """Do something and keep j++ open if it breaks."""
        self.warned = None
        system.SEEN.clear()
        self.changed = self.renewed = False
        self.jobs += 1
        self.purpose = ""
        self.no_admin = False           # the password wasn't given in this job: don't ask again just to look
        (name, about), self.starting, stopped = self.starting, (None, None), False
        outer = self.trail.begin(name, about)
        try:
            while True:
                try:
                    fn()
                    break
                except Again:
                    self.form = self.walk = None
        except system.Left:                 # Esc while it was looking for something: simply back
            self.form = self.walk = None
            if self.msg.endswith(("...", "\u2026")):
                self.msg, self.details = "", None
        except KeyboardInterrupt:
            self.say("Stopped.")
        except (Stop, Back):
            self.form, self.walk, stopped = None, None, True
            self.say("Stopped. Nothing was changed.")
        except OSError as e:
            if e.errno not in (errno.ENOSPC, errno.EDQUOT, errno.EROFS):
                own.remember_error(f"typed: {redact(str(getattr(self, 'whole', '')))[:200]}\n{traceback.format_exc()}")
                self.say(f"Something went wrong in j++: {e.__class__.__name__}: {e}", bad=True)
            else:
                self.say("This disk can only be read right now, so nothing was saved. To see why, type: what's wrong" if e.errno == errno.EROFS else
                         "The disk is full, so nothing was saved. To make room, type: what uses the most space", bad=True)
        except Exception as e:
            own.remember_error(f"typed: {redact(str(getattr(self, 'whole', '')))[:200]}\n{traceback.format_exc()}")
            self.say(f"Something went wrong in j++: {e.__class__.__name__}: {e}", bad=True)
        finally:
            self.jobs -= 1
            self.trail.end(outer, stopped)
        if self.after and self.renewed:     # the list is empty now, or it wasn't made again
            _, _, self.msg, self.msg_bad, self.details = self.after
            self.after = None
        self.changed = self.changed or self.renewed
        if self.changed:
            self.health_cache = None
            self.live.refresh()
            self.now.forget()
            inside.forget()

    def card_thing(self, idx):
        """What a card or the status panel is about, for the right mouse button."""
        if idx is None:
            return None
        if idx == 0:
            problems = self.health()[1]
            first = (watch.loud(problems) or problems or [None])[0]
            return Thing("alert", first["name"], text=first["text"], what=first["kind"], title=first["text"]) if first else None
        it = self.stack[-1].items[idx]
        return Thing("card", it.title, item=it, at=idx)

    # ---------- what can be clicked in the boxes of the home screen ----------
    def spot(self, does, what):
        """A click on something in a box of the home screen, or in the line at the top. One click chooses the box, a double click
        opens: a number or a favorite its own place, and the picture the box itself. The name of a server is the only exception: one
        click, and all boxes show that one. In the line at the top one click is enough, like for every button.
        does: ("open", a place or a job), and with more: ("open", a job, what it is about) or ("open", a place, a job there, what it is about)."""
        kind, name, *more = does
        idx, top = self.click(*self.pointer), kind == "open" and name in ("alerts", "servers")
        if kind != "server" and not top:
            if what not in ("double", "right") or kind == "picture":
                if idx is not None and what in ("click", "double", "right"):
                    self.stack[-1].sel, self.stack[-1].marked = idx, True
                self.aimed = None
            if what == "double":
                self.enough()
            elif what != "right":
                return True
        if kind == "picture":
            if what == "double" and idx is not None:
                self.safely(lambda: self.open_item(idx))
            return True
        if kind == "vm":                                    # a virtual machine that isn't in the list yet
            if what == "right":
                self.safely(lambda: self.context(Thing("vm", name, on=True, state="running")))
            else:
                self.safely(lambda: servers.connect_vm(self, name))
            return True
        if kind == "server":
            pulse = self.live.pulse
            if what == "right":
                self.safely(lambda: self.context(Thing("farserver", name, title=name or socket.gethostname())))
            elif what == "click":                           # one click: all boxes show that server
                pulse.view = name or None
                self.msg, self.details, self.aimed = "", None, None
            elif what == "double" and name:
                pulse.view = name
                self.safely(lambda: servers.work_there(self, pulse.viewed))
            return True
        if what == "right":
            if kind == "pin":
                self.safely(lambda: self.context(Thing("pinned", name, title=favorites.facts(name)[0])))
            return kind == "pin"
        if top and what != "click":
            return True
        if top:
            self.one_click()
        if name == "favorites":
            self.stack = [self.stack[0], favorites.screen(self)]
        elif name == "alerts":
            self.show_health()
        elif name == "servers":
            self.switch_server()
        elif kind == "open" and not self.live.pulse.viewed.here and does != homeboxes.SERVERS:
            servers.work_there(self, self.live.pulse.viewed)
        else:
            self.msg, self.details, self.aimed = "", None, None
            if len(more) == 2:
                name, more = more[0], more[1:]
            self.run_action(name, *more)
        return True

    def switch_server(self):
        """A click on the name of the server in the line at the top: which one shall all boxes show?"""
        found = self.live.pulse

        def how(m):
            if m.state != "on":
                return "doesn't answer" if m.state == "away" else "connecting"
            return f"processor {homeboxes.percent_of(m.cpu)}, memory {homeboxes.percent_of(m.mem)}"
        wide = max(len(m.name) for m in found.all)
        rows = [(f"{m.name:<{wide}}  {'this server, ' if m.here else ''}{how(m)}", " " + asc("\u2713") if m is found.viewed else "") for m in found.all]
        i = self.popup(*self.pointer, "Show which server?", [*rows, ("Add a server", "")])
        if i == len(rows):
            self.run_action("servers.add")
        elif i is not None:
            m = found.all[i]
            found.view = None if m.here else m.name

    def go_back(self):
        if len(self.stack) == 1:
            self.live.pulse.view = None                     # Esc on the home screen: back to this server
        if len(self.stack) > 1:
            self.stack.pop()
        self.msg, self.details = "", None

    # ---------- Linux ----------
    def run_linux(self, line):
        line = line.strip()
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        if tokens and tokens[0] == "cd" and len(tokens) < 3:
            path = os.path.expanduser(tokens[1] if len(tokens) > 1 else "~")
            try:
                os.chdir(path)
                self.folder = os.getcwd()
                self.trail.add("Linux command", f"cd {quote(self.folder)}", typed=True)
                self.say(f"Now in {self.folder}")
            except OSError as e:
                self.say(f"cd: {path}: {e.strerror}", bad=True)
            return
        if tokens and tokens[0] in ("j++", "jpp"):
            self.stack = [self.stack[0]]
            self.say("You're in j++. This is the home screen.")
            return
        if self.goes_inside(line):
            return
        self.warned = None
        if self.lock.locked and line in ("top", "htop"):
            line = {"top": "top -s", "htop": "htop --readonly"}[line]     # without their kill keys
        ok, reason = self.allowed(line)
        if not ok:
            self.say(reason, bad=not reason.startswith("Stopped"))
            return
        why = guard.danger(line)
        if why and not self.confirm("this Linux command", [
                "You typed:", "", "    " + line, "", why, "j++ can't put it back."], 2, "yes"):
            return
        env = None
        if self.lock.locked:                    # less can start other programs; switch that off
            env = dict(os.environ, LESSSECURE="1", SYSTEMD_PAGERSECURE="1")
        self.leave()
        print(f"\n$ {line}")
        code = self.in_terminal(["bash", "-c", line], env)
        if not own_screen(tokens):
            self.press_enter(f"\n[{'done' if code == 0 else meaning(code)}] Press Enter to go back to j++ ")
        history.add("Linux command", line, look=guard.read_only(line))
        self.come_back()
        self.say(f"Ran: {line}" if code == 0 else f"{line}: {meaning(code)}", bad=code not in (0, 130))

    def on_screen(self, page=True, title=""):
        self.trail.shown(page, title)

    def keep_out(self, secret):
        self.trail.secret(secret)

    def inner(self, name, target):
        self.trail.inner(name, target)

    def answered(self, text):
        self.trail.answered(text)

    def opened(self, what, line):
        self.trail.opened(what, line)

    def linux_shell(self):
        """L: the normal Linux shell. It starts in the folder that was open last, under the commands of what was done in j++. The Up
        arrow has them, too: bash reads them from a file that it deletes at once, and they don't go to ~/.bash_history."""
        if not self.may_change("open the Linux shell"):
            return
        rc_dir = os.path.expanduser("~/.cache/jpp")
        os.makedirs(rc_dir, exist_ok=True)
        rc, left, done = (os.path.join(rc_dir, f"lshell.{kind}") for kind in ("rc", "folder", "list"))
        with contextlib.suppress(OSError):
            os.remove(done)
        lines = self.trail.lines()
        if lines:
            with os.fdopen(os.open(done, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", errors="replace") as f:
                f.write("\n".join(lines) + "\n")
        with open(rc, "w") as f:
            f.write('[ -f ~/.bashrc ] && . ~/.bashrc\n'
                    'export JPP_LMODE=$$\n'
                    'unalias j++ jpp 2>/dev/null\n'
                    'function j++ { exit 0; }\nfunction jpp { exit 0; }\n'      # j++() is an error with bash-completion
                    'PS1="(L) ${PS1:-\\u@\\h:\\w\\$ }"\n'
                    # j++ typed as somebody else (su, sudo -u) may only end the shell of that person. Then this one goes too.
                    'jpp_back() { local e=$?; [ $e = 129 ] && exit 0; [ -n "$JPP_DONE" ] && { history -r "$JPP_DONE"; command rm -f "$JPP_DONE"; unset JPP_DONE; }; return $e; }\n'
                    'PROMPT_COMMAND="jpp_back;$PROMPT_COMMAND"\n'
                    + (f'JPP_DONE={shlex.quote(done)}\n' if lines else "") +
                    f'JPP_LEFT={shlex.quote(left)}\n'
                    '[ -n "$(trap -p EXIT)" ] || trap \'pwd > "$JPP_LEFT"\' EXIT\n'
                    'echo "Linux shell. Type exit, press Ctrl+D or type j++ to go back to j++."\n')
        try:
            os.chdir(getattr(self, "folder", None) or os.getcwd())
        except OSError:                     # it is gone, or only admins may go in
            pass
        self.leave()
        self.window_size.back()
        print("\n" + "\n".join(self.trail.above()))
        self.in_terminal(["bash", "--rcfile", rc, "-i"])
        with contextlib.suppress(OSError):
            os.remove(done)
        try:                                # the next L goes on where this one was
            with open(left) as f:
                self.folder = f.read().rstrip("\n") or os.getcwd()
            os.remove(left)
            os.chdir(self.folder)
        except OSError:
            pass
        self.come_back()
        self.window_size.grow()
        self.say("Back in j++, where you left off.")

    # ---------- help and search ----------
    def show_help(self):
        # One line per sentence group: the page wraps them to the width of the window.
        self.page("Help", re.sub(r"(?<![.:?!)])\n  (?=\S)", " ", HELP) + f"\nj++ version {__version__}. History is in ~/.local/share/jpp/.")

    def help_for_screen(self):
        """?: what can be done on this very screen."""
        scr = self.stack[-1]
        out = []
        if len(scr.crumbs) == 1:
            out = ["This is the home screen. It shows how the server is doing, and the areas. An alert is red.", ""]
            out += [f"{it.key}  {it.title}: {it.body}" for it in scr.items[1:]]
        else:
            out = ["This is " + " \u203a ".join(scr.crumbs[1:]) + ".", ""]
            for it in scr.items[1:]:
                out.append(f"{it.key}  {it.title}" + (f": {it.body}" if it.body else ""))
        out += ["", "Press the number, or move with the arrows and press Enter.",
                "Mouse: one click only chooses, a double click opens, and the right button shows what you can do.",
                "Esc goes back one level.",
                *(["Type what you need in plain English, or any Linux command, and press Enter.",
                   "A and Enter lists everything j++ can do. For the whole guide, type help and press Enter."] if len(scr.crumbs) == 1 else
                  ["Type a word and press Enter to search here. Only the options of this screen are searched.",
                   "The name of another area or section takes you there at once, like databases or vpn.",
                   "Any Linux command works too. For the whole guide, type help and press Enter."])]
        self.page("Help for this screen", "\n".join(out))

    def window(self):
        """(area, screen) that is open: ("Network", "IP address"), ("Network", ""), or ("", "") on the home screen.
        What is typed there is searched only in it."""
        area, rest = self.area_in(self.stack[-1].crumbs)
        return area, rest[0] if area and rest and any(s["name"] == rest[0] for s in spec.BY_NAME[area]["subs"]) else ""

    @staticmethod
    def area_in(crumbs):
        """(the area of an address, the names after it)."""
        area, rest = "", crumbs[1:]
        while rest and rest[0] in spec.BY_NAME and spec.BY_NAME[rest[0]]["inside"] == area:      # a box, and a topic in it
            area, rest = rest[0], rest[1:]
        return area, rest

    # ---------- the line at the top: Home > Security > Security updates ----------
    def where(self):
        """The address of what is open. A job that was searched on the home screen, or in another window, shows where it
        lives, and not where the search was."""
        here = super().where()
        if self.running not in menus.PLACE or not self.stack or favorites.is_open(self):
            return here
        area, screen = self.window()
        homes = [(a, s) for a, s, o in spec.every() if o["action"] == self.running]
        near = [(a, s) for a, s in homes if area and spec.belongs(a, area) and screen in ("", s)]
        if near and (screen or here[-1] == "More"):
            return here
        a, s = (near or homes)[0]
        return ["j++"] + ([a["inside"]] if a["inside"] else []) + [a["name"]] + ([s] if s != "More" else [])

    def place_of(self, crumbs):
        """The name of the screen with this address, like "go:Security/Security updates", or None."""
        area, rest = self.area_in(crumbs)
        place = "go:" + "/".join([area] + rest)
        return place if area and place in match.SCREENS else None

    def is_place(self, crumbs):
        return any(scr.crumbs == crumbs for scr in self.stack) or bool(self.place_of(crumbs))

    def go_to(self, crumbs):
        """Somebody clicked on a name in the line at the top. The screens under it stay as they were left."""
        if self.msg == "Stopped. Nothing was changed.":         # of course: they went somewhere else
            self.msg = ""
        if self.stack[-1].crumbs == crumbs:
            self.live.pulse.view = None if len(crumbs) == 1 else self.live.pulse.view
            return
        self.buf = ""
        known = next((n for n, scr in enumerate(self.stack) if scr.crumbs == crumbs), None)
        if known is not None:
            self.stack = self.stack[:known + 1]
        elif crumbs == SETTINGS_PLACE:                                 # on top of what is open, so Back goes on where they were
            self.stack.append(self.area_screen(spec.SETTINGS))
        elif self.place_of(crumbs):
            self.stack = self.way_to(self.place_of(crumbs))

    def not_here(self, words, place):
        self.say(f'"{words}" isn\'t in {place}. Here you can only search its own options. Press Esc to go back, or type a place, like: open databases', bad=True)

    def search(self, words=None):
        if favorites.is_open(self):
            favorites.look_for(self, words)
            return
        area, screen = self.window()
        words = words or self.ask(f"Search in {screen or area} for:" if area else "Search everything j++ can do for:")
        if not words:
            return
        found = match.find(words, area, screen, places=not area)
        if area and not found:
            self.not_here(words, screen or area)
            return
        rows = [] if area else self.by_name(words)[0]
        rows += [(label, where, lambda a=a: self.run_action(a), None) for _, a, label, where in found]
        if not rows:
            self.say(f"Nothing matches {words}. Try A and Enter: that lists everything j++ can do.")
            return
        self.pick_found(f"Search: {words}" + (f" in {screen or area}" if area else ""), rows, f"{system.many(len(rows), 'line')}")

    def by_name(self, line, own=False):
        """What on this server has this name: ([(name, what it is, how to open it, Thing)], is it the whole name?)."""
        name, kinds = lookup.asked(line)
        found, whole = lookup.things(self, name, kinds, own) if name else ([], False)
        return [(called, what, lambda t=t: self.open_thing(t), t) for called, what, t in found], whole

    def pick_found(self, title, rows, note, once=False):
        """rows: [(name, where, what to do, Thing or None)]"""
        long = max(len(r[0]) for r in rows)
        self.pick(title, [f"{r[0]:<{long}}  {r[1]}".rstrip() for r in rows], [r[2] for r in rows], note, once=once, things=[r[3] for r in rows])

    def open_path(self, path):
        """A path typed on its own: a folder opens, a text file is shown. False when it is a program."""
        real = os.path.abspath(os.path.expanduser(path))
        if os.path.isdir(real):
            files.open_folder(self, real)
        elif os.path.isfile(real) and not os.access(real, os.X_OK):
            files.view(self, real)
        elif not os.path.lexists(real):
            self.say(f"There's no file or folder called {path}.", bad=True)
        else:
            return False
        return True

    # ---------- what was typed ----------
    def handle_word(self, low, line):
        """The words from the key bar and a few more. True when it was one of them."""
        if low == "back":
            self.go_back()
        elif low in ("menu", "home"):
            self.stack = [self.stack[0]]
        elif low == "actions":
            self.all_actions()
        elif low in ("theme", "colours", "colors", "corners"):
            self.pick_look()
        elif low == "help":
            self.show_help()
        elif low == "?":
            self.help_for_screen()
        elif low == "details":
            self.show_details()
        elif low == "status" and match.named(low):           # also the name of some jobs
            self.same_name(line, ("What needs attention", "on this server", self.show_health, None))
        elif low == "search" and match.named(low) and not favorites.is_open(self):
            self.same_name(line, ("Search everything that j++ can do", "", self.search, None))
        elif low in ("status", "fix", "fixes", "alerts", "fix it"):
            self.details = None
            self.show_health()
        elif low in ("undo", "u"):
            self.run_action("history.undo")
        elif low == "search" or low.startswith("search ") and not re.match(r"search (the )?(\w+ )?logs?\b", low) and not match.understand(line) and not match.named(line):
            self.search(line[7:].strip() or None)
        elif low in ("exit", "quit", "q"):
            raise SystemExit(0)
        elif low in ("mouse on", "mouse off"):
            self.mouse = low.endswith("on")
            self.settings["mouse"] = self.mouse
            save_settings(self.settings)
            self.set_mouse(self.mouse)
            self.say(f"Mouse is {'on' if self.mouse else 'off'}. j++ remembers this.")
        elif low == "lock":
            if self.lock.on:
                self.lock.close()
                subprocess.run(["sudo", "-k"], capture_output=True, stdin=subprocess.DEVNULL)
                self.say("Locked. Changes ask for the admin password again.")
            else:
                self.run_action("look.toggle")
        elif low == "unlock":
            if not self.lock.locked:
                self.say("Nothing is locked. Changes are allowed.")
            elif self.may_change("unlock changes"):
                self.say(f"Unlocked for {lookonly.minutes()} minutes. Type lock to lock sooner.")
        elif low == "paste":
            self.safely(lambda: files.paste(self, os.getcwd()))
        else:
            return False
        return True

    def same_name(self, line, first):
        """A word that means something by itself, and is the name of some jobs too: the list shows all of them."""
        area, _ = self.window()
        jobs = [r[1] for r in match.named(line)]
        mine = {o["action"] for a, _, o in spec.every() if area and spec.belongs(a, area)}
        here = [j for j in jobs if j in mine]
        rows = [self.job_row(line, j) for j in here] + [first] + [self.job_row(line, j) for j in jobs if j not in here]
        self.pick_found(f'"{line}"', rows, "More than one thing has this name.", once=True)

    def handle_text(self, text):
        line = text.strip()
        self.buf = ""
        self.typed = self.whole = line
        if not line:
            return
        if line in "Ll":
            self.linux_shell()
            return
        if line in "AaUuQqFfSs":
            line = {"A": "actions", "U": "undo", "Q": "exit", "F": "favorites", "S": "settings"}[line.upper()]
        elif re.fullmatch(r"(/|~/|\.{1,2}/)\S*|~|\.\.", line) and line != "/" and \
                (os.path.lexists(os.path.expanduser(line)) or "/" in line[1:]):
            self.msg, self.details = "", None
            if self.open_path(line):
                return
        elif line.startswith("/") and "/" not in line[1:] and not os.path.exists(line.split()[0] if line[1:] else ""):
            self.msg, self.details = "", None
            self.search(line[1:].strip() or None)            # "/logs" searches, "/usr/bin/id" runs
            return
        low = line.lower()
        if low != "details":
            self.msg, self.msg_bad, self.details = "", False, None
        if match.route(line) != "trouble" and self.goes_inside(line):
            return
        if self.real_sql(line):
            self.sql_here(line)
            return
        if query.is_query(line):
            self.ask_server(line)
            return
        scr = self.stack[-1]
        if len(self.stack) > 1:         # the name of something on this very screen, like "Restart" or "Status"
            here = [i for i, it in enumerate(scr.items) if it.title.lower() == low]
            if here:
                scr.sel = here[0]
                self.open_item(here[0])
                return
        if self.handle_word(low, line) or favorites.typed(self, line):
            return
        if low.isdigit() or low in ("-", "="):
            scr = self.stack[-1]
            for i, it in enumerate(scr.items):
                if low in (it.key, str(it.num)):
                    scr.sel = i
                    self.open_item(i)
                    return
            self.say(f"There's no {low} here.", bad=True)
            return
        if low.startswith("l ") and len(line) > 2:
            self.run_linux(line[2:])
            return
        if self.window()[0] in ("", "Apps and websites") and browser.is_address(line) and not self.own_site(line):
            self.run_action("browser.open", None, {"url": line})
            return
        jump, asked = match.place(line, self.window()[0])
        if asked and not match.named(line):                       # "open databases" and "go to vpn" work in every window
            self.run_action(jump)
            return
        kind = match.route(line)
        if kind == "linux":
            self.run_linux(line)
            return
        if kind == "not" and not match.misspelt(line):       # "Never load a module" is the name of a job
            self.say("You wrote \"not\", so I didn't run anything. Tell me what you'd like instead.")
            return
        self.handle_request(line, kind == "trouble")

    def own_site(self, line):
        """Is this the address of a website on this server? Then there is more to do with it than looking."""
        host = re.sub(r"(?i)^https?://", "", line).split("/")[0].split(":")[0].lower()
        return not line.lower().startswith("http") and lookup.things(self, host, ("sites",))[1]

    def ask_server(self, line):
        """A question in SQL, or in words like it, about the server itself. It only reads."""
        before = self.running
        self.safely(lambda: query.ask(self, line))
        if self.pending and not self.typed_in and self.running in menus.PLACE:
            self.typed_in = menus.PLACE[self.running]
        self.running = before

    # ---------- a sentence: the best job on top, and close ones to choose from ----------
    def job_row(self, line, action, said=None, words=None, note=""):
        """One line of the list: (name, where it lives, what to do, None). What the sentence said already goes along."""
        label, area, screen = match.find_label(action)
        if action in match.SCREENS:
            a, sub, _ = match.SCREENS[action]
            return f"Open {(sub or a)['name']}", a["name"] if sub else a["inside"] or "Home", lambda: self.run_action(action), None
        target, names = (None, said) if said is not None else match.names_in(line, action)
        if said is None and names and action.startswith(DB_JOBS) and not any("{server}" in p for p in spec.PHRASES.get(action, ())):
            names = inside.where(self, line, names)
        if action == "files.open" and said is None and not target and files.folder_named(self, line):
            target, words = files.folder_named(self, line), f"{label}: {os.path.basename(files.folder_named(self, line))}"
        exact = said is None and next((v for _, a, v in match.understand(line) if a == action and v), None)
        shown = [str(v) for v in (exact or {}).values() if len(exact) == 1 or not str(v).isdigit()]            # "shop", not "shop, 5" for 5 minutes
        name = words or label + (f": {', '.join(shown)}" if 0 < len(shown) < 4 else "")

        def start():
            self.msg = note
            self.run_action(action, target, names)
            if note and not self.msg.startswith("I read"):
                self.msg = note + self.msg
        return name, f"{area} \u203a {screen}", start, None

    def neighbours(self, action, area="", screen=""):
        """The other jobs next to this one, to fill up the list."""
        homes = [(a, s) for a, s, o in spec.every() if o["action"] == action and (not area or spec.belongs(a, area) and screen in ("", s))]
        near = [o["action"] for home in homes[:1] for a, s, o in spec.every() if (a["name"], s) == (home[0]["name"], home[1])]
        if area:
            near += [o["action"] for a, s, o in spec.every() if spec.belongs(a, area) and screen in ("", s)]
        return near

    def list_jobs(self, title, rows, jobs, line, note="", area="", screen="", last=None):
        """Show the list. rows: the lines that come first. jobs: what else fits, the best first. It is filled up with the
        jobs next to them, so there are always some close ones to choose from. last: the line at the end."""
        done, out, most = set(), [], MOST_LINES - bool(last)
        for job in [*rows, *jobs]:
            row = job
            if isinstance(job, str):
                if job in done:
                    continue
                done.add(job)
                row = self.job_row(line, job, note=note)
            if row[:2] not in [r[:2] for r in out] and len(out) < most:
                out.append(row)
        first = next((j for j in jobs if isinstance(j, str) and j not in match.SCREENS), None)
        for job in self.neighbours(first, area, screen) if first else ():
            if len(out) >= most:
                break
            if job not in done and spec.JOBS[job]["label"] not in [r[0].split(": ")[0] for r in out]:
                done.add(job)
                out.append(self.job_row(line, job, note=note))
        if last and last[0] not in [r[0] for r in out]:
            out.append(last)
        if screen:
            out = [(r[0], "", *r[2:]) if r[3] is None and r[1].endswith(f"\u203a {screen}") else r for r in out]
        self.pick_found(title, out, note + ("The best one is on top. Enter takes it, or pick another." if out[1:] else "This one fits."), once=True)

    def handle_window(self, line, trouble=False):
        """Something typed inside an area: only the jobs of the window that is open are searched. True when it was handled."""
        area, screen = self.window()
        if not area:
            return False
        rows, clearly = match.within(line, area, screen)
        quick = match.quick(line)
        if quick:                                           # five looks at the server that are wanted from everywhere
            self.list_jobs(f'"{line}"', [self.job_row(line, quick)], [r[1] for r in rows if r[1] != quick], line)
            return True
        jump, _ = match.place(line, area)
        if jump in (f"go:{area}", f"go:{area}/{screen}"):
            jump = None                                     # there already
        if jump and (not rows or rows[0][0] < (1.2 if len(match.key_words(line)[0]) > 1 else 0.2)):     # no option here has that name
            self.run_action(jump)
            return True
        if rows and rows[0][0] < 1.5 and missing.asked_for(line):
            return False
        if not clearly:
            anywhere, _ = match.match(line)
            if match.sure(anywhere) and anywhere[0][1] in match.hints(self.heard):         # j++ itself said to type this
                return False
        jobs = [r[1] for r in rows]
        db = [] if area != "Databases" else self.inside_rows(line, jobs, clearly, may_ask=True, here=True)
        if not rows and not db:
            self.not_here(line, screen or area)
            return True
        fixes = match.without_names(line, match.key_words(line)[1])
        note = "I read " + ", ".join(f'"{a}" as "{b}"' for a, b in fixes) + ". " if fixes and rows else ""
        self.list_jobs(f'"{line}" in {screen or area}', db, jobs, line, note, area, screen, last=self.job_row(line, jump) if jump else None)
        return True

    def inside_rows(self, line, jobs, sure, may_ask=False, here=False):
        """The databases that a sentence is about, and server jobs for them, when it is about what is in a database. The rest
        of the list comes after that. jobs: what else fits; the best one stays first when it is surely that. here: it was
        typed in the area Databases."""
        keys = "" if match.understand(line) or match.named(line) else inside.redis_hint(line)
        if keys:                                            # what is in Redis goes with its own commands
            return [self.job_row(line, "redis.open", {"hint": keys}, "Open Redis")]
        found = inside.about(self, line, may_ask, here)
        if found and found.deep and any(j.startswith(DB_JOBS) for j in jobs):       # "add a column to orders" isn't about a person
            jobs[:] = [j for j in jobs if j.startswith(DB_JOBS)]
        own = self.own_setting(line, found)
        if own:
            return own
        best = jobs[0] if jobs else ""
        exact = [a for _, a, _ in match.understand(line)]
        own = bool(exact) and exact[0].startswith((*DB_JOBS, "backup.")) or bool(match.named(line)) or sure and best.startswith("db") and not (found.deep or found.base and best.startswith("dbset."))
        own = own or best.startswith("db") and bool(re.match(r"(?i)(?:please\s+)?(?:import|export|load)\s", line))     # a file goes in or out: that is done from outside
        own = own or found.who and sure and best.startswith("db") and inside.outside(line, spec.PHRASES.get(best, ()))       # "rules for database passwords"
        if not found.rows and found.deep and not own:       # it is done inside a database, and there is none yet
            first = ("db.install", "Install a database server first") if not databases.engines() else ("db.create", "Create a database first") if self.can_look() else ("db.tables", "Open a database")     # their names need the password
            return [self.job_row(line, first[0], {}, first[1])]
        if not found or own and (found.who or not found.deep and not found.named):
            return []
        rows = inside.lines(self, found, line=line)
        more = [self.job_row(line, job, said, words) for job, said, words in inside.close_jobs(found)]
        whole = inside.server_job(found, line)                      # "back up shop", "export crm": a job for the whole database
        if whole and (not own or whole[0] == best):
            first = self.job_row(line, *whole)
            return [*rows, *more] if first[0] in [r[0] for r in rows] else [first, *rows[:3], *more[:3]]       # "open shop" is what the rows do
        about = (not best.startswith(DB_JOBS) or best.startswith("dbset.")) and not own and (found.table and not found.everyday or found.user and not match.is_here("person", found.user) or found.base and re.search(r"(?i)\bdatabase\b", line) or found.base and best.startswith("dbset.") and not exact)
        if (own or not found.deep and (sure or not found.named or found.everyday)) and not about:
            return [*(self.job_row(line, j) for j in jobs[:1 if own or sure else 4]), *rows[:3], *more[:2]]
        return [*rows, *more[:4 if len(rows) < 3 else 2]]

    def handle_request(self, line, trouble=False):
        if favorites.is_open(self):
            favorites.look_for(self, line)
            return
        if not trouble and self.handle_window(line):
            return
        results, fixes = match.match(line)
        away = missing.asked_for(line)
        if away:
            self.say(f"j++ can't do that yet: {away[0]}. In Linux it goes with {away[1]}. For the Linux shell, type L.", bad=True)
            return
        note = ""
        fixes = match.without_names(line, fixes)
        if fixes:
            note = "I read " + ", ".join(f'"{a}" as "{b}"' for a, b in fixes) + ". "
        self.search_home(line, results, note, trouble)

    OWN_SETTING = re.compile(r"(?i)^(?:please\s+)?(?:set|change|show|what\s+is|what's|increase|raise|lower)\s+(?:the\s+)?(?:database\s+)?(?:setting\s+)?([a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?:\s*(?:=|\bto\b)\s*(.+?))?\s*\??$")

    def own_setting(self, line, found=None):
        """"set random_page_cost to 1.5": a setting of the database with its real name, which has no sentence of its own."""
        m = self.OWN_SETTING.match(line.strip())
        if not m or match.understand(line) or not databases.engines() or found and found.table:
            return []
        said = {"name": m.group(1).lower(), **({"text": m.group(2)} if m.group(2) else {})}
        return [self.job_row(line, "dbset.any", said, f"The database setting {said['name']}" + (f": {said['text']}" if "text" in said else ""))]

    def search_home(self, line, results, note, trouble=False):
        """Home searches everything: the jobs, the areas and sections, and the names of what is on this server."""
        single, sure, jump = len(line.split()) == 1, match.sure(results), match.place(line)[0]
        jobs = [r[1] for r in results]
        if trouble:
            wrong = "What's wrong? Find the cause", "and offer a fix", lambda: doctor.whats_wrong(self, None, line), None
            self.list_jobs(f'"{line}"', [wrong], [j for j in jobs if j != "services.wrong"] + ["services.wrong"], line)
            return
        if self.typed_in and not single:                            # typed on a list: the jobs of that list come first
            rows, clearly = match.within(line, *self.typed_in)
            if clearly and rows[0][1] not in jobs[:1]:
                jobs = [rows[0][1]] + [j for j in jobs if j != rows[0][1]]
                sure = True
        mine, whole = self.by_name(line, own=True)
        if single and not whole and jump and (not sure or not match.only_shows(jobs[0]) or jobs[0] in match.SCREENS):       # "printer": that section
            too = [r[1] for r in match.named(line) if not jump.endswith(r[3].split(" \u203a ")[-1])]
            if too:                                                 # and a job somewhere else has just that name: "certificate"
                self.pick_found(f'"{line}"', [self.job_row(line, jump), *(self.job_row(line, j) for j in too)], "More than one thing has this name.", once=True)
            else:
                self.run_action(jump)
            return
        if not whole and not (sure and match.understand(line)):
            mine, whole = self.by_name(line)
        if whole and len(mine) == 1 and single and (not results or match.strange(line)):              # just "anita"
            mine[0][2]()
            return
        db = [] if single else self.inside_rows(line, jobs, sure, may_ask=not mine, here=bool(self.typed_in) and self.typed_in[0] == "Databases")
        if not mine and not db and (not results or results[0][0] < 0.15):
            self.say(note + "I didn't find that. Try other words, a number, or type help. "
                            "If something is broken, type: what's wrong", bad=True)
            return
        odd = match.strange(line)
        if self.own_setting(line):
            sure = False
        if odd and not mine and not db and results[0][0] < 0.75:
            note += f'I don\'t know what "{odd[0]}" is. '
        low = line.lower()
        rows = [*(self.job_row(line, j, note=note) for j in jobs[:1] if sure and not db and not (whole and not match.understand(line))), *db, *mine[:4]] if not (whole and not db) or sure and not single and match.understand(line) else [*mine[:4], *db]
        last = (f"Run {low}", "Linux", lambda: self.run_linux(low), None) if single and match.is_program(low) else None
        self.list_jobs(f'"{line}"', rows, jobs if db or mine or not jobs or results[0][0] >= 0.15 else [], line, note, last=last)

    # ---------- real SQL, typed outside a database ----------
    def goes_inside(self, line):
        """createuser, mysql -e "...", psql -c "...": Linux commands that send SQL into a database. The line of j++ only stands
        for Linux jobs, so it says where such a command belongs."""
        name = inside.through_linux(line)
        if name:
            what = "a command into Redis" if name in ("redis-cli", "valkey-cli") else "a command into a database" if name.startswith("mongo") else "SQL into a database"
            self.say(f"I didn't run that. {name} sends {what}, and that isn't done from here. Press L for the Linux shell and type it there.", bad=True)
        return bool(name)

    def real_sql(self, line):
        """Is this SQL for a database, and not a question to the server itself (select * from people)?"""
        if not dbopen.on_the_server(line):
            return False
        here = self.has_databases()
        if here and not query.is_query(line):
            return True
        named = [w.lower() for w in re.findall(r"(?i)\b(?:from|into|update|table|join|describe|desc)\s+[`\"]?([\w.$-]+)", dbopen.bare_names(line))]
        if any(w in tables.SAID for w in named):
            return False
        if here and inside.about(self, line).table or re.match(r"(?i)\s*(insert\s+into|(create|alter|drop|truncate)\s+table)\s", line):
            return True
        if any(query.table_of(w) for w in named):           # a name with a mistake in it
            return False
        return not re.match(r"(?i)\s*(select|with)\b", line) if here else bool(re.match(r"(?i)\s*(update\s+\S+\s+set|delete\s+from)\s", line))

    def has_databases(self):
        return bool(databases.engines()) or bool(databases.here())

    SQL_JOBS = [(r"create\s+(database|schema)", "db.create"), (r"drop\s+(database|schema)", "db.drop"),
                (r"set\s+global|alter\s+system|show\s+.*variables", "db.settings"), (r"show\s+(full\s+)?processlist|kill", "db.running"), (r"(start|stop|show|reset)\s+(slave|replica|master)", "dbcopy.status"), (r"load\s+data|copy|insert", "db.import"), (r"optimize|vacuum|analyze", "db.optimize"), (r"repair|check", "db.check")]

    def sql_here(self, line):
        """SQL doesn't run on the server line. Show the databases it can be for, and jobs of the server that are close to it."""
        if not databases.engines():
            self.say("SQL runs inside a database, and there is none here yet. Type: install a database", bad=True)
            return
        found = inside.about(self, line)
        if not found:
            found = inside.Found([(db, d, "") for db, tables, _ in inside.names(self, ask=True) for d in list(tables)[:4]][:6], True, False)
        if dbopen.OF_PSQL.match(line.strip()):
            found.rows = [r for r in found.rows if r[0].kind == "postgres"] or found.rows
        rows = inside.lines(self, found, sql=line.strip()) or [("Open a database", "its name is asked", lambda: self.run_action("db.tables", None, {"sql": line.strip()}), None)]
        jobs = [job for pattern, job in self.SQL_JOBS if re.match(rf"(?i)\s*(?:{pattern})\b", line)]
        more = [self.job_row("", job, said, words) for job, said, words in inside.close_jobs(found)]
        self.list_jobs("SQL", [*self.own_setting(line), *rows, *more[:3]], [*jobs, "db.console", "db.list", "db.backup", "db.import"], "", "SQL runs inside a database, pick one. ")

    # ---------- the main loop ----------
    def loop(self):
        while True:
            if self.pending:
                line, self.pending = self.pending, None
                if isinstance(line, Place):
                    self.typed_in = None
                    if not isinstance(line, Here):
                        self.go_to(line.crumbs)
                    continue
                self.safely(lambda: self.handle_text(line))
                self.typed_in = None
                continue
            self.draw()
            k = self.getkey()
            if k is None or k == "resize":
                idle = os.environ.get("TMOUT", "")
                if idle.isdigit() and int(idle) and time.monotonic() - self.last_key > int(idle):
                    raise SystemExit(0)                     # log out people who do nothing, also from j++
                continue
            self.last_key = time.monotonic()
            scr, k = self.stack[-1], self.climb(k)
            if isinstance(k, Place):
                self.msg, self.details = "", None
                self.go_to(k.crumbs)
                continue
            if not k:
                continue
            if k == "mouse":
                y, x, what = self.pressed()
                if isinstance(what, tuple) and what[0] == "place":
                    self.msg, self.details, self.aimed = "", None, None
                    self.go_to(what[1])
                    continue
                if isinstance(what, tuple) and what[0] in ("server", "pin", "open", "vm", "picture"):
                    self.spot(what, self.did)
                    continue
                if isinstance(what, tuple):
                    k = what[1] or ""
                    if k in LETTERS and k != "?":
                        self.safely(lambda: self.handle_text(k) if k != "/" else self.search())
                        continue
                    if k == "enter" and not self.buf.strip():       # the search icon, with nothing typed yet
                        self.safely(self.search)
                        continue
                else:
                    if what in ("up", "down"):
                        self.wheel(what == "down")
                    elif what:
                        idx = self.click(y, x)
                        if what == "double" and self.aimed is not None:
                            idx = self.aimed                # the card of the first click, also when the cards moved a bit
                            self.safely(lambda: self.open_item(idx))
                        elif idx is not None:
                            scr.sel, scr.marked = idx, True
                        self.aimed = idx if what == "click" else None
                        if what == "right":
                            self.draw()
                            self.safely(lambda: self.context(self.card_thing(idx)))
                    continue
            if k == "enter":
                if self.buf.strip():
                    self.safely(lambda: self.handle_text(self.buf))
                elif scr.marked:
                    self.safely(lambda: self.open_item(scr.sel))
                else:
                    scr.marked = True
            elif k == "esc":
                away, self.buf = self.leaves(self.buf), ""
                if away:
                    self.go_back()
            elif k in ("^c", "^u"):
                self.buf = ""
            elif k == "backspace" or k in ("left", "right") and self.buf:
                self.buf = self.after_key(k, self.buf)
            elif k in ("tab", "btab"):
                scr.sel = (scr.sel + (1 if k == "tab" else -1)) % len(scr.items) if scr.marked else scr.sel
                scr.marked = True
            elif k == "up" and not scr.sel:
                self.look_up()                              # above the box with the disk and the memory
            elif k in ("up", "down", "left", "right"):
                self.move(k)
            elif k == "pgdn":
                scr.sel = min(len(scr.items) - 1, scr.sel + 2 * scr.cols)
            elif k == "pgup":
                scr.sel = max(0, scr.sel - 2 * scr.cols)
            elif k == "home":
                self.stack = [self.stack[0]]
                self.msg = ""
            elif k == "f1" or k == "?" and not self.buf:
                self.safely(self.help_for_screen)
            elif not self.buf and k in [it.key for it in scr.items if it.num is not None]:
                self.acted_at = time.monotonic()
                self.safely(lambda: self.handle_text(k))
            else:
                self.buf = self.after_key(k, self.buf)


DB_JOBS = ("db.", "dbuser.", "dbtable.", "dbcopy.", "dbcluster.", "dbset.", "dblook.", "dbfiles.", "dbtime.", "dbquery.", "dbguard.", "dbaudit.", "dbbackup.", "otherdb.", "redis.", "sqlite.", "mongo.")
MOST_LINES = 9                  # of the list for a sentence: the best one and eight close ones


HELP = asc("""How to use j++

Say it: type what you need in plain English and press Enter, like "add a user called anita" or
  "why is the disk full". Small typos are fixed. You always get a list: the best one on top and up to
  eight close ones. Enter takes the best one, or pick another. "undo", "help", numbers, places and
  Linux commands work at once, without a list. If you write "not" or "don't", j++ runs nothing.
Home: each box shows how the server is doing now. The bars and the graph move by themselves. Stopped
  things, and all that is over 80%, are red. One click chooses a box. A double click on a number or a
  line opens what it is about, and on the picture the whole box.
  The five people: orange is logged in now, white has an account, grey is a free place.
Settings: the sun at the top of every screen, or S and Enter. How the server is set now stands on each
  card: its name, clock, network, people, power, updates and more. "About this server" tells the rest.
Search: on the home screen, what you type is searched in everything. Inside an area only in that area,
  and inside a section, like IP address, only in the options of that section. One word is enough
  there: in Databases, "backup" shows the jobs for its backups. Esc goes back, to search more. A click
  on the search picture at the left is the same as Enter. Five looks work from everywhere: "ip
  address", "disk space", "who's logged in", "uptime" and "open ports".
Places: "open vpn" or "go to firewall" takes you there at once from every screen, without Esc. Inside
  an area the name alone is enough, like "databases". On the home screen a name can also show a list.
Forms: a job shows all its questions together in one short form. Enter goes to the next one, Esc one
  back. Then you see all your answers and exactly what will happen. Esc there goes back to the form.
  Nothing changes before you say yes.
Actions: type A and press Enter for everything j++ can do, in plain English, area by area. Inside an
  area it shows only what is there. Type a word to find something, and pick a line to start.
Numbers: press the number on a card to open it. After 9 come 0, - and =, like on the keyboard. In a
  list, type the number and press Enter.
Favorites: box 8 has what you pin there, and nothing else. Open it, type a word, and click on what you
  want: a check mark shows that it is pinned. Or type "pin mailboxes" anywhere, or use the right mouse
  button on a card. To remove one: the right mouse button, A and Enter in Favorites, or type "remove
  mailboxes from favorites".
SQL: ask the server itself, on any screen, like "select name from people where admin = yes" or "files
  from /var/log where size is over 100 MB". Broken SQL works too, like "select process where runtime > 2
  mins": what was understood stands above the answer. It only reads, and never looks into your
  databases. To see what you can ask, type "select * from tables".
Databases: plain English and the right mouse button stand for Linux commands: install, start, stop,
  back up, restore, logs, settings, ports. What is inside a database goes with its real command: rows,
  tables, users and their rights. Open it first, like "open database shop". SQL that you type there
  goes to that database, exactly as you typed it. In Redis it is a Redis command, like "del cart:7".
  When you say "add a column to orders" or "add a database user" outside, the top of the list opens
  the right database, and says how the SQL looks.
Alerts: the line at the top says in red what is wrong. When nothing is wrong, it says nothing. A click
  on it opens a page with all of them. The right mouse button there shows what you can do: go to the
  problem, repair it, or be quiet about it. The disk, the memory and the processor turn red above 80%.
Servers: the box Machines shows your servers. One click on a server, and all boxes on the home screen
  are about that one: the only thing in the boxes that needs just one. A double click works on it. A
  click on the name of the server at the top shows all of them, too.
  Virtual machines that run here stand there too: a double click connects to one, and from then on it has a
  place in the box like every server. Esc on the home screen is back to this server.
Arrows: move between the cards. Enter opens one. In what you typed, Left and Right move the pointer.
  Only Backspace deletes.
Mouse: one click chooses a box or a line, a double click opens it. In the line at the top and for the
  keys at the bottom one click is enough. The wheel scrolls everywhere. The right button shows what
  you can do with the thing under it, like a site, a person or a service. Next to things, it shows the
  jobs of that screen. The last line, "More jobs", is the whole list of A. Esc closes the menu.
  The line at the top, like Home > Security > Security updates, says where you are. One click on a
  name in it goes there. Or with the arrows: up, over the box at the top, then left or right, and Enter.
Back: the orange Back at the top left goes to the screen you came from, like Esc. From the home screen
  straight to the logs, and Back is the home screen again. The arrows never leave the screen.
Letters: type one and press Enter. L Linux shell, S settings, U undo, Q exit. / searches, like "/logs".
  ? explains the screen you are on.
Linux: type any Linux command, like "ls -la" or "sudo systemctl status ssh". It runs as it is.
  Commands that delete data (rm -r, find -delete, mkfs...) ask first, and then once more.
Linux shell: type L and press Enter, also in a folder that is open. It starts in that folder, or in the
  one you opened last. Above it stand the Linux commands of everything you did in j++, and the Up arrow
  brings them back. Passwords are never in them. Type exit, j++ or Ctrl+D to come back.
Names: the name of a job, exactly as it is in the lists, starts that job.
Words: back, home, help, undo, search, actions, details, exit.

Something is broken? Say it: "nginx won't start", "no internet", "what's wrong", or paste an
  error message. j++ explains the cause and offers a fix. Nothing is fixed without asking you.
  If it can't tell, "create a report" puts the logs an expert needs into one file.

Files: type a folder, like /var/log, to open it. Everything in it is a small box with its name and its
  size. A double click opens it, and the box Up goes one folder up. Ctrl and a click chooses several,
  Delete takes all of them. The right button next to the boxes has a new text file, sorting by size,
  and the classic view with one line for each file. Logs, the Trash, backups and what a search found
  look the same.
Texts: a text file or a log opens as a clean page. Write in it, and Ctrl+S saves. The right button has
  Undo, Cut, Copy, Paste, Delete and Select all. In a log, errors are red and warnings yellow.
  Ctrl+F finds a word: type it between the quotes. When it is there more than once, the two small
  arrows go from one to the next. F1 shows all keys there.
Browser: in Apps and websites. Or type a web address, like debian.org. It is a real browser: programs
  in a page work, and pictures are made of dots. Click on links, buttons and fields, and type into
  them. The box at the bottom takes another address, or words to search for. Ctrl+F finds a word.
  Back is the page before, and Close or Esc leaves the browser. Downloads go to the folder Downloads.
Live view: what uses the server right now. A click on the head of any column sorts by it, and a second
  click turns it round. The right button on a program: end it, or restart its service.

Undo: what j++ changes can be undone with "undo", or later in Security \u203a History. Before it deletes
  something for good it asks: press Y, or click, and then once more.

Look-only mode: everybody can look, but changes ask for the admin password. Type "read only mode"
  to turn it on, "unlock" to allow changes for a while and "lock" to lock again. How long that is,
  5 minutes to 8 hours: "unlock for 30 minutes".

People: an operator may restart services and read logs, a viewer may only look. Type "give a role".
  Security \u203a History shows who changed what, and when.

Lock-out guard: j++ refuses to block remote login (SSH, port 22) or to remove the last admin.
  The Linux shell (L) is not guarded.

Theme: type "theme" to choose round or square corners, small or big dots, or simple colours. PuTTY can
  only draw round corners and small dots when its font has them (Window > Appearance), like DejaVu
  Sans Mono.

Copying text: hold Shift while you select it, because the mouse works in j++. Shift and the right
  button is the menu or the paste of your own terminal. "mouse off" gives the whole mouse back to the
  terminal, and "mouse on" takes it again.
""")


def check():
    ok, problems, disk, mem = system.health()
    if ok:
        print(f"All good {S['dot']} Disk {disk}% {S['dot']} Memory {mem}%")
    else:
        print("; ".join(p["text"] for p in problems) +
              f" {S['dot']} Disk {disk}% {S['dot']} Memory {mem}%")
    return 0 if ok else 1


# What systemd, or an undo, starts without a screen.
BACKGROUND = {"--backup": backup.background, "--watch": watch.background, "--rights-save": rights.save, "--rights-restore": rights.restore,
              "--dhcp-look": netserver.dhcp_look, "--snmp": monitor.background, "--update-apps": appmore.background, "--dyndns": nettools.background, "--countries": fwmore.background,
              "--scan-viruses": virus.background, "--watch-files": virus.file_background, "--encrypted-backup": vault.background, "--whole-copy": whole.background,
              "--db-measure": dblook.background, "--db-time": dbsafe.background, "--rows-to-sql": dbmove.file_to_sql, "--db-convert": dbmove.convert, "--db-fetch": dbmove.fetch,
              "--mail-question": dbmove.mail_background, "--daily-report": dbmove.daily_background, "--status-page": sitemore.background, "--cloud-name": cicd.background,
              "--take-settings": own.background}


def leave_shell():
    """j++ typed in the Linux shell that j++ opened (also after sudo -i or bash there): go back to it."""
    pid, chain, name = os.getpid(), [], {}
    while pid > 1:
        try:
            with open(f"/proc/{pid}/stat") as f:
                text = f.read()
            name[pid], parent = text[text.index("(") + 1:text.rindex(")")], int(text.rsplit(")", 1)[1].split()[1])
            with open(f"/proc/{parent}/cmdline", "rb") as f:
                command = f.read().split(b"\0")
        except (OSError, ValueError, IndexError):
            return False
        chain.append(pid)
        if any(c.endswith(b"/jpp/run.py") for c in command[:4]) and len(chain) > 1:
            break
        pid = parent
    else:
        return False
    print("Back to j++.")
    kept = 0
    for shell in chain[:0:-1]:                              # from the outside in, but not this program itself
        try:
            os.kill(shell, signal.SIGHUP)
        except PermissionError:                             # it belongs to somebody else
            kept += name[shell] in ("bash", "sh", "dash", "zsh", "fish")
        except ProcessLookupError:
            pass
    if kept > 1:                                            # the one that j++ opened goes by itself
        print("Type exit until you see j++ again.")
    return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    here = os.environ.get("PATH", "/usr/bin:/bin").split(":")           # people often don't have the admin programs in theirs
    os.environ["PATH"] = ":".join(here + [p for p in ("/usr/local/sbin", "/usr/sbin", "/sbin") if p not in here])
    os.umask(os.umask(0o077) | 0o022)               # nobody else may write in what j++ makes, whatever the shell says
    if argv and argv[0] in ("--version", "-V"):
        print(f"j++ {__version__}")
        return 0
    if argv and argv[0] in ("--help", "-h"):
        print("j++: a plain-English home screen for your Debian server.\n\n"
              "  j++            open j++\n  j++ --check    print the status bar and exit\n"
              "  j++ --version  show the version\n  j++ WORDS      open j++ and do that, like: j++ show the disks\n\nInside j++, type help. The manual: man j++")
        return 0
    if argv and argv[0] == "--check":
        return check()
    if argv and argv[0] in BACKGROUND:
        return BACKGROUND[argv[0]](argv[1:])
    if leave_shell():
        return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("j++ needs a terminal. Try j++ --check for a one-line status.")
        return 1
    os.environ.setdefault("ESCDELAY", "50")
    window = Window(load_settings().get("window", True))
    terminal = theme.ask_terminal(first=window.wish())
    window.asked()
    term = os.environ.get("TERM", "")
    os.environ["TERM"] = theme.better_term(term)            # only for j++'s own screens
    words, hello, reborn = " ".join(a for a in argv if not a.startswith("--")), os.environ.pop("JPP_SAYS", ""), []

    def run(scr):
        if term:
            os.environ["TERM"] = term
        app = None
        try:
            app = App(scr, terminal)
            system.MEANWHILE = app.breathe
            app.window_size = window
            if not window.fits and window.on and not app.settings.get("small"):
                app.settings["small"] = True                    # said once
                save_settings(app.settings)
                app.say("j++ is made for a window of 124 x 42 letters. Pull at the corner of this one to see everything big.")
            app.buf = terminal.typed
            app.safely(lambda: network.pending(app))
            if hello:
                app.say(hello)
            app.pending = app.pending or words or None
            app.loop()
        except SystemExit:
            if app is not None and app.reborn:
                reborn.append(app.reborn)
    try:
        curses.wrapper(run)
    finally:
        system.MEANWHILE = None
        window.back()
    if reborn:
        os.environ["JPP_SAYS"] = reborn[0]
        os.execv("/usr/bin/j++", ["/usr/bin/j++"])
    print("Bye from j++. Type j++ to open it again.")
    return 0
