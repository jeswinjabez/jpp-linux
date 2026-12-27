"""j++: the home screen, the eight areas, plain-English input and Linux passthrough."""
import curses
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

from . import __version__, actions, doctor, files, guard, history, live, lookonly, match, spec, system, theme
from .theme import S, asc
from .ui import LETTERS, Item, Screen, Ui

SETTINGS = os.path.expanduser("~/.config/jpp/settings.json")

FULLSCREEN = {"top", "htop", "btop", "nano", "vi", "vim", "nvim", "less", "more", "man", "ssh",
              "tmux", "screen", "mc", "watch", "emacs", "bash", "sh", "zsh", "python3"}


def load_settings():
    try:
        with open(SETTINGS) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS, "w") as f:
        json.dump(data, f, indent=2)


def mark_for(level):
    return {1: " " + S["dag"], 2: " " + S["ddag"]}.get(level, "")


def option_items(options, more=None):
    """Options as numbered boxes: 1 to 8 are the common jobs, 9 is More."""
    items = [Item(i + 1, o["label"], o["desc"], "option", o, mark_for(o["level"]), o["action"] is None)
             for i, o in enumerate(options[:8])]
    if more:
        items.append(Item(9, "More", " \u00b7 ".join(m["label"] for m in more), "more", more))
    return items


def options_note(options):
    if options and all(o["action"] is None for o in options):
        return "Not built yet in this version. Each option shows the Linux command to use for now."
    return ""


class MachineFacts(guard.Facts):
    """What the lock-out guard needs to know, asked from this machine only when needed."""

    def __init__(self, ui):
        self.ui = ui
        self.ssh_ports = system.ssh_ports()
        self.client_ip = system.client_ip()
        self.ssh_installed = system.have("sshd")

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
        return self._ask("ufw", "show", "added")

    def ufw_numbered(self, number):
        rows = self._ask("ufw", "status", "numbered") or []
        return next((r for r in rows if re.match(rf"\[\s*{number}\]", r)), "")

    def iptables_input(self):
        code, out = self.ui.capture(["iptables", "-S", "INPUT"], root=True)
        return out.splitlines() if code == 0 else None


class App(Ui):
    ready = {}                          # examples that already do something, for each area

    def __init__(self, scr, terminal=None):
        super().__init__(scr)
        self.settings = load_settings()
        self.terminal = terminal or theme.Terminal()
        self.cpu, self.cpu_time = system.Cpu(), 0
        self.tries = -1                 # which suggestion Tab put in the input box
        self.dress()
        self.mouse = self.settings.get("mouse", True)
        self.health_cache, self.health_time = None, 0
        self.lock = lookonly.Lock()
        self.live = live.Live()
        self.clip = None                # (mode, path) from Ctrl+C or Ctrl+X in a folder
        self.warned = None              # a lock-out warning already answered with yes
        self.changed = False
        self.refused = None             # why the last command wasn't even tried
        self.stack = [self.home()]
        os.environ["JPP_RUNNING"] = "1"
        self.setup_curses()
        self.live.start()

    # ---------- status ----------
    def health(self, force=False):
        if force or self.health_cache is None or time.time() - self.health_time > 20:
            self.health_cache = system.health()
            self.health_time = time.time()
        return self.health_cache

    def health_line(self):
        ok, problems, disk, mem = self.health()
        if ok:
            return "Everything looks good", "ok"
        more = f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""
        return problems[0]["text"] + more, "bad"

    def meters(self):
        _, _, disk, mem = self.health()
        if time.monotonic() - self.cpu_time > 2:
            self.cpu_time = time.monotonic()
            self.cpu.look()
        return [("Disk", disk), ("Memory", mem), ("CPU", self.cpu.percent)]

    def status_base(self, status):
        """"health", an area's number, or a ready list of (text, mood)."""
        if isinstance(status, list):
            return status
        health = self.health_line()
        if status == "health" or status == 8:
            return [health]
        count = self.live.counts.get(status)
        rows = [(count.long, {"red": "bad", "yellow": "warn"}.get(count.tone, "ok")) if count else ("Looking\u2026", "plain")]
        return rows + ([health] if health[1] == "bad" else [])

    def badge(self):
        if not self.lock.on:
            return ""
        return "LOOK ONLY" if self.lock.locked else f"UNLOCKED {self.lock.minutes_left()} min"

    def card_line(self, item):
        if item.kind != "area":
            return None
        count = self.live.counts.get(item.num)
        return (count.card, count.tone) if count else (["\u2026"], "faint")

    def strip(self, scr):
        it = scr.items[scr.sel]
        if it.kind == "area":
            return [s["name"] for s in it.data["subs"]], \
                f"Enter opens {it.title}. A and Enter lists everything you can do there."
        if it.kind == "sub":
            return [o["label"] for o in it.data[1]["options"]], ""
        if it.kind == "more":
            return [o["label"] for o in it.data], ""
        if it.kind == "option":
            text = it.title + (f": {it.body}" if it.body else "") + "."
            if it.stub:
                return None, text + " Not built yet; Enter shows the Linux command."
            return None, text + {1: " Asks first.", 2: " Can't be undone."}.get(it.data["level"], "")
        if it.kind == "status":
            return None, "Enter shows how to fix it." if not self.health()[0] else "Enter shows the details."
        return None, ""

    def suggestions(self):
        """Things to try on this screen. Clicking one, or Tab, puts it in the input box."""
        if not self.health()[0]:
            return ["what's wrong"] + [t for t in self._examples() if t != "what's wrong"]
        return self._examples()

    def _examples(self):
        scr = self.stack[-1]
        if len(scr.crumbs) == 1:
            web = self.live.counts.get(1)
            first = "install nginx" if web and web.short == "none yet" else "restart nginx"
            return [first, "what is filling the disk", "show my sites", "what is my ip", "install security updates"]
        area = next((a for a in spec.AREAS if a["name"] == scr.crumbs[1]), None)
        if not area:
            return ["what's wrong", "create a report"]
        if area["name"] not in self.ready:                   # only sentences that do something already
            found = [(s, match.match(s["example"])[0]) for s in area["subs"]]
            self.ready[area["name"]] = [s for s, r in found if r and r[0][1] in actions.ACTIONS]
        found = sorted(self.ready[area["name"]], key=lambda s: s["name"] != scr.crumbs[-1])
        return [s["example"] for s in found] or ["what's wrong", "help"]

    def has_actions(self):
        scr = self.stack[-1]
        return any(it.kind in ("area", "sub") for it in scr.items)

    def all_actions(self):
        """A: everything that can be done in the chosen area or sub-screen, in one list."""
        it = self.stack[-1].items[self.stack[-1].sel]
        if it.kind == "area":
            rows = [(s["name"], o) for s in it.data["subs"] for o in s["options"] + s["more"]]
            rows += [("More", o) for o in it.data["more"]]
        elif it.kind == "sub":
            rows = [(it.title, o) for o in it.data[1]["options"] + it.data[1]["more"]]
        else:
            self.open_item(self.stack[-1].sel)
            return
        rows = [r for r in rows if r[1]["action"]]
        if not rows:
            self.say(f"Nothing in {it.title} is built yet. It comes in a later version.")
            return
        wide, long = max(len(name) for name, _ in rows), max(len(o["label"]) for _, o in rows)
        i = self.choose(f"Everything in {it.title}",
                        [f"{o['label']:<{long}}  {name:<{wide}}  {o['desc']}" for name, o in rows])
        if i is not None:
            self.run_option(rows[i][1])

    # ---------- how j++ looks ----------
    def dress(self):
        """Use the corners and colours that were chosen for this kind of terminal."""
        kind = self.terminal.kind
        look = self.settings.get("look", {}).get(kind, {})
        nested = os.environ.get("TERM", "").startswith(("tmux", "screen"))      # tmux hides what is around it
        usual = "square" if kind in ("putty", "linux") or nested else "round"
        theme.characters("plain" if not self.terminal.utf8 else look.get("corners", usual))
        self.simple = look.get("simple", False)

    def pick_look(self, first=False):
        """Three boxes to compare. Only the person at the screen can see which one is drawn well."""
        while True:
            samples = []
            for n, (name, glyphs) in enumerate((("Round", theme.ROUND), ("Square", theme.SQUARE), ("Plain", theme.ASCII))):
                line, side = ("-", "|") if name == "Plain" else ("\u2500", "\u2502")
                samples.append([glyphs["tl"] + line * 12 + glyphs["tr"], f"{side} {n + 1}  {name:<7} {side}",
                                glyphs["bl"] + line * 12 + glyphs["br"]])
            rows = [[("Which box has neat corners and closed lines on your screen?", self.at("text", bold=True))], []]
            rows += [[("   ".join(s[n] for s in samples), self.at("blue"))] for n in range(3)]
            rows += [[], [("Round is the nicest. If its corners are missing or odd, take Square.", self.at("soft"))]]
            keys = [("1", "round"), ("2", "square"), ("3", "plain"), ("Esc", "keep it")]
            if not first:
                rows += [[], [("4  All colours    ", self.at("mauve" if not self.simple else "soft")),
                              ("5  Only simple colours, if the screen looks wrong", self.at("mauve" if self.simple else "soft"))]]
                keys[3:3] = [("4 5", "colours")]
            self.frame(["j++", "Theme"], rows, "", [("Set how j++ looks in this window", "plain")], keys=keys,
                       hint="Type a number")
            k = self.getkey()
            if k in ("1", "2", "3", "4", "5", "esc", "enter", "^c"):
                look = self.settings.setdefault("look", {}).setdefault(self.terminal.kind, {})
                if k in ("1", "2", "3"):
                    look["corners"] = ("round", "square", "plain")[int(k) - 1]
                elif k in ("4", "5") and not first:
                    look["simple"] = k == "5"
                elif first:
                    look["corners"] = "square"
                save_settings(self.settings)
                self.dress()
                self.start_colours()
                self.say("Type theme to change this later." if first else "This is how j++ looks here from now on.")
                if k not in ("4", "5"):
                    return

    # ---------- screens ----------
    def home(self):
        return Screen(["j++"], "",
                      [Item(a["num"], a["name"], a["items"], "area", a) for a in spec.AREAS],
                      example="show my sites")

    def area_screen(self, a):
        items = [Item(i + 1, sub["name"], sub["items"], "sub", (a, sub)) for i, sub in enumerate(a["subs"])]
        if a["more"]:
            items.append(Item(9, "More", " \u00b7 ".join(m["label"] for m in a["more"]), "more", a["more"]))
        everything = [o for s in a["subs"] for o in s["options"]]
        return Screen(["j++", a["name"]], "", items, example=a["example"], status=a["num"],
                      note=options_note(everything) or ("" if everything else "This area comes in a later version."))

    def sub_screen(self, a, sub):
        return Screen(["j++", a["name"], sub["name"]], "", option_items(sub["options"], sub["more"]),
                      example=sub["example"], status=a["num"], legend=True,
                      note=options_note(sub["options"]) if sub["options"]
                      else "This screen comes in a later version of j++.")

    def more_screen(self, scr, more):
        return Screen(scr.crumbs + ["More"], "", option_items(more), status=scr.status, legend=True)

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
        """Could this person get admin rights at all?"""
        return os.geteuid() == 0 or system.have("sudo") and (
            system.me() in system.admins() or
            subprocess.run(["sudo", "-n", "true"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0)

    def ensure_root(self, why=""):
        if os.geteuid() == 0:
            return True
        if not system.have("sudo"):
            self.say("This needs admin rights and sudo isn't installed. Log in as root, "
                     "or install sudo.", bad=True)
            return False
        if subprocess.run(["sudo", "-n", "true"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0:
            return True
        if not self.can_admin():
            self.say(f"This needs admin rights, and {system.me()} isn't an admin here.", bad=True)
            return False
        self.leave()
        print("\nj++ needs your password for admin rights" + (f" ({why})" if why else "") + ".")
        ok = subprocess.run(["sudo", "-v"]).returncode == 0
        self.come_back()
        if not ok:
            self.say("No admin rights, so nothing was run.", bad=True)
        return ok

    def may_change(self, what=""):
        """In look-only mode, ask for the admin password before a change. True to go ahead."""
        if not self.lock.locked:
            return True
        if not lookonly.ask_password(self, what or "a change"):
            return False
        self.lock.open()
        return True

    def blocked(self, command):
        """Would this lock everybody out? Then say why and return True. For use before asking."""
        verdict = guard.lockout(command, MachineFacts(self))
        if verdict and verdict[0] == guard.REFUSE:
            self.refused = verdict[1]
            self.say(verdict[1], bad=True)
            return True
        return False

    def allowed(self, command):
        """The one gate every command goes through. Returns (go ahead, reason if not)."""
        if guard.read_only(command):
            return True, ""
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

    def capture(self, cmd, root=False, input_text=None, timeout=60):
        """Run a command and return (code, output). root=True runs it with admin rights."""
        cmd, self.refused = list(cmd), None
        ok, reason = self.allowed(cmd)
        if not ok:
            self.refused = reason
            return 1, reason
        if root and os.geteuid() != 0:
            if guard.read_only(cmd) and not self.can_admin():
                pass            # looking around without admin rights: show what Linux lets them see
            elif not self.ensure_root(" ".join(cmd)[:60]):
                self.refused = self.msg or "Admin rights weren't given, so nothing was run."
                return 1, self.refused
            else:
                cmd = ["sudo", "-n"] + cmd
        return system.run(cmd, timeout=timeout, input_text=input_text)

    def interactive(self, cmd, root=False, wait=True, note=""):
        self.refused = None
        ok, reason = self.allowed(cmd)
        if not ok:
            self.refused = reason
            self.say(reason, bad=True)
            return 1
        shown, full = cmd, ["sh", "-c", cmd]
        if root and os.geteuid() != 0 and not (guard.read_only(cmd) and not self.can_admin()):
            if not self.ensure_root(cmd[:60]):
                return 1
            shown, full = "sudo " + cmd, ["sudo"] + full
        self.leave()
        print(f"\n$ {shown}")
        if note:
            print(note)
        code = self.in_terminal(full)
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
            elif self.health(force=True)[0]:
                _, _, disk, mem = self.health()
                self.page("Status", f"Everything looks good.\n\nDisk {disk}% used.\nMemory {mem}% used.\n"
                                    f"Running for {system.uptime()}.\nNo services have failed.")
            else:
                self.open_fixes(self.health()[1])
            return
        self.msg, self.details = "", None
        if it.kind == "area":
            self.stack.append(self.area_screen(it.data))
        elif it.kind == "sub":
            self.stack.append(self.sub_screen(*it.data))
        elif it.kind == "more":
            self.stack.append(self.more_screen(scr, it.data))
        elif it.kind == "option":
            self.run_option(it.data)
        elif it.kind == "action":
            self.run_action(*it.data)
        elif it.kind == "call":
            self.safely(it.data)

    def open_fixes(self, problems):
        items = []

        def add(title, body, action, target=None):
            items.append(Item(len(items) + 1, title, body, "action", (action, target)))
        for p in problems:
            if p["kind"] == "service":
                add(f"What's wrong with {p['name']}?", f"{p['text']}. Finds the cause and offers a fix.",
                    "services.wrong", p["name"])
                add(f"Restart {p['name']}", "Often enough by itself", "services.restart", p["name"])
            elif p["kind"] == "disk":
                add("Make room on the disk", p["text"], "services.wrong")
                add("Show the biggest folders", "", "disks.biggest", "/")
            elif p["kind"] == "memory":
                add("Top by memory", p["text"], "proc.mem")
        self.show(Screen(["j++", "Fixes"], "The status box stays red until this is fixed.", items[:9]))

    def run_option(self, o):
        if o["action"] is None:
            lines = [f"{o['label']} isn't built yet in this version."]
            if o["hint"]:
                lines += ["", "For now, the Linux command is:", "", "    " + o["hint"],
                          "", "You can type it in j++ and it runs as it is."]
            self.page(o["label"], "\n".join(lines))
            return
        self.run_action(o["action"])

    def run_action(self, action_id, target=None):
        if action_id in match.SCREENS:
            area, sub, _ = match.SCREENS[action_id]
            self.stack = [self.stack[0], self.area_screen(area)] + ([self.sub_screen(area, sub)] if sub else [])
        elif action_id in match.STUBS:
            self.run_option(match.STUBS[action_id][0])
        elif action_id in actions.ACTIONS:
            self.safely(lambda: actions.ACTIONS[action_id](self, target))
        else:
            self.say("That isn't built yet in this version.")

    def safely(self, fn):
        """Do something and keep j++ open if it breaks."""
        self.warned = None
        self.changed = False
        try:
            fn()
        except KeyboardInterrupt:
            self.say("Stopped.")
        except Exception as e:
            self.say(f"Something went wrong in j++: {e.__class__.__name__}: {e}", bad=True)
        if self.changed:
            self.health_cache = None
            self.live.refresh()

    def go_back(self):
        if len(self.stack) > 1:
            self.stack.pop()
            self.msg, self.details = "", None
        else:
            self.say("You're on the home screen. Type exit to leave j++.")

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
                self.say(f"Now in {os.getcwd()}")
            except OSError as e:
                self.say(f"cd: {path}: {e.strerror}", bad=True)
            return
        if tokens and tokens[0] in ("j++", "jpp"):
            self.say("You're already in j++.")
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
        first = os.path.basename(tokens[0]) if tokens else ""
        if first == "sudo" and len(tokens) > 1:
            first = os.path.basename(tokens[1])
        env = None
        if self.lock.locked:                    # less can start other programs; switch that off
            env = dict(os.environ, LESSSECURE="1", SYSTEMD_PAGERSECURE="1")
        self.leave()
        print(f"\n$ {line}")
        code = self.in_terminal(["bash", "-c", line], env)
        if first not in FULLSCREEN:
            self.press_enter(f"\n[{'done' if code == 0 else f'exit code {code}'}] Press Enter to go back to j++ ")
        history.add("Linux command", line)
        self.come_back()
        self.say(f"Ran: {line}" + ("" if code == 0 else f" (exit code {code})"), bad=code != 0)

    def linux_shell(self):
        if not self.may_change("open the Linux shell"):
            return
        rc_dir = os.path.expanduser("~/.cache/jpp")
        os.makedirs(rc_dir, exist_ok=True)
        rc = os.path.join(rc_dir, "lshell.rc")
        with open(rc, "w") as f:
            f.write('[ -f ~/.bashrc ] && . ~/.bashrc\n'
                    'export JPP_LMODE=1\n'
                    'j++() { exit 0; }\n'
                    'jpp() { exit 0; }\n'
                    'PS1="(L) ${PS1:-\\u@\\h:\\w\\$ }"\n'
                    'echo "Linux shell. Type exit, press Ctrl+D or type j++ to go back to j++."\n')
        self.leave()
        self.in_terminal(["bash", "--rcfile", rc, "-i"])
        self.come_back()
        self.say("Back in j++, where you left off.")

    # ---------- help and search ----------
    def show_help(self):
        # One line per sentence group: the page wraps them to the width of the window.
        self.page("Help", re.sub(r"(?<![.:?!)])\n  (?=\S)", " ", HELP) + f"\nj++ version {__version__}. History is in ~/.local/share/jpp/.")

    def search(self, words=None):
        words = words or self.ask("Search every option for:")
        if not words:
            return
        found = []
        wl = words.lower()
        for a in spec.AREAS:
            for s in a["subs"] + [{"name": "More", "options": a["more"], "more": []}]:
                for o in s["options"] + s["more"]:
                    hay = f"{o['label']} {o['desc']} {s['name']} {a['name']}".lower()
                    score = sum(1 for w in wl.split() if w in hay or match.fix_typo(w)[0] in hay)
                    if score:
                        found.append((score, o, f"{a['name']} \u203a {s['name']}"))
        found.sort(key=lambda r: -r[0])
        if not found:
            self.say(f"Nothing matches {words}.")
            return
        self.show(Screen(["j++", f"Search: {words}"], "Pick a number.", [
            Item(n + 1, o["label"], where, "option", o, mark_for(o["level"]), o["action"] is None)
            for n, (_, o, where) in enumerate(found[:9])], legend=True))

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
        elif low in ("help", "?"):
            self.show_help()
        elif low == "details":
            self.show_details()
        elif low in ("status", "fix", "fixes", "alerts", "fix it"):
            self.stack = [self.stack[0]]
            self.details = None
            self.stack[0].sel = 0
            self.open_item(0)
        elif low in ("undo", "u"):
            self.run_action("history.undo")
        elif low == "search" or low.startswith("search ") and not re.match(r"search (the )?(\w+ )?logs?\b", low):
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
                self.say("Unlocked for 5 minutes. Type lock to lock sooner.")
        elif low == "paste":
            self.safely(lambda: files.paste(self, os.getcwd()))
        else:
            return False
        return True

    def handle_text(self, text):
        line = text.strip()
        self.buf = ""
        if not line:
            return
        if line == "L":
            self.linux_shell()
            return
        if line in LETTERS and line in "AUQ":
            line = {"A": "actions", "U": "undo", "Q": "exit"}[line]
        elif line.startswith("/") and "/" not in line[1:] and not os.path.exists(line.split()[0] if line[1:] else ""):
            self.msg, self.details = "", None
            self.search(line[1:].strip() or None)            # "/logs" searches, "/usr/bin/id" runs
            return
        low = line.lower()
        if low != "details":
            self.msg, self.msg_bad, self.details = "", False, None
        if self.handle_word(low, line):
            return
        if low.isdigit():
            scr = self.stack[-1]
            for i, it in enumerate(scr.items):
                if it.num == int(low):
                    scr.sel = i
                    self.open_item(i)
                    return
            self.say(f"There's no {low} here.", bad=True)
            return
        if low.startswith("l ") and len(line) > 2:
            self.run_linux(line[2:])
            return
        if match.is_trouble(line):
            self.safely(lambda: doctor.whats_wrong(self, None, line))
            return
        if match.is_linux(line):
            self.run_linux(line)
            return
        if match.has_negation(line):
            self.say("You wrote \"not\", so I didn't run anything. Tell me what you'd like instead.")
            return
        self.handle_request(line)

    def handle_request(self, line):
        results, fixes = match.match(line)
        note = ""
        if fixes:
            note = "I read " + ", ".join(f'"{a}" as "{b}"' for a, b in fixes) + ". "
        if not results or results[0][0] < 0.15:
            self.say(note + "I didn't find that. Try other words, a number, or type help. "
                            "If something is broken, type: what's wrong", bad=True)
            return
        top = results[0]
        second = results[1][0] if len(results) > 1 else 0
        if top[0] >= 0.75 and top[0] - second >= 0.1:
            self.msg = note
            self.run_action(top[1], match.extract_target(line, top[1]))
            if note and not self.msg.startswith("I read"):
                self.msg = note + self.msg
            return
        self.show(Screen(["j++", f'"{line}"'], note + "Which one did you mean? Pick a number.", [
            Item(n + 1, label, where, "action", (aid, match.extract_target(line, aid)))
            for n, (_, aid, label, where) in enumerate(results[:9])]))

    # ---------- the main loop ----------
    def loop(self):
        while True:
            if self.pending:
                line, self.pending = self.pending, None
                self.safely(lambda: self.handle_text(line))
                continue
            self.draw()
            k = self.getkey()
            if k is None or k == "resize":
                continue
            scr = self.stack[-1]
            if k == "enter":
                if self.buf.strip():
                    self.safely(lambda: self.handle_text(self.buf))
                else:
                    self.safely(lambda: self.open_item(scr.sel))
            elif k == "esc":
                if self.buf:
                    self.buf = ""
                else:
                    self.go_back()
            elif k in ("^c", "^u"):
                self.buf = ""
                if k == "^c":
                    self.say("Cleared. Type exit to leave j++.")
            elif k == "backspace" or (k == "left" and self.buf):
                self.buf = self.buf[:-1]
            elif k in ("tab", "btab"):
                tries = self.suggestions()
                if tries:
                    self.tries = (self.tries + (1 if k == "tab" else -1)) % len(tries) if self.buf in tries else 0
                    self.buf = tries[self.tries]
            elif k in ("up", "down", "left", "right"):
                self.move(k)
            elif k == "pgdn":
                scr.sel = min(len(scr.items) - 1, scr.sel + 2 * scr.cols)
            elif k == "pgup":
                scr.sel = max(0, scr.sel - 2 * scr.cols)
            elif k == "home":
                self.stack = [self.stack[0]]
                self.msg = ""
            elif k == "f1":
                self.show_help()
            elif k == "mouse":
                y, x, what = self.getclick()
                pill = next((t for r, x0, x1, t in self.hot if r == y and x0 <= x < x1), None)
                if what in ("up", "down"):
                    self.move(what)
                elif what and pill:
                    self.buf = pill
                elif what:
                    idx = self.click(y, x)
                    if idx is not None:
                        scr.sel = idx
                        if what == "double":
                            self.safely(lambda: self.open_item(idx))
            elif k.isdigit() and not self.buf and k != "0":
                self.safely(lambda: self.handle_text(k))
            elif len(k) == 1 and k.isprintable():
                self.buf += k


HELP = asc("""How to use j++

Numbers: press 1 to 9 to open a card. Inside an area, 1 to 8 are the common jobs and 9 is More.
Arrows: move between the cards. Enter opens one, Esc goes back.
Letters: type one capital letter and press Enter. L Linux shell, A everything you can do in the
  chosen area, U undo, Q exit. / searches, like "/logs". ? shows this help.
Tab: puts one of the suggestions in the input box.
Plain English: type what you need, like "restart nginx" or "what is filling the disk".
  Small typos are fixed. If more than one thing fits, you get a numbered list.
  If you write "not" or "don't", j++ runs nothing.
Linux: type any Linux command, like "ls -la" or "sudo systemctl status ssh". It runs as it is.
  Commands that delete data (rm -r, find -delete, mkfs...) ask you to type yes.
  You can also type l and then a command, like "l top".
Linux shell: type capital L and press Enter. Type exit, Ctrl+D or j++ to come back.
Words: back, menu (home screen), help, undo, search, details, exit.

Something is broken? Say it: "nginx won't start", "no internet", "what's wrong", or paste an
  error message. j++ explains the cause and offers a fix. Nothing is fixed without asking you.
  If it can't tell, "create a report" puts the logs an expert needs into one file.

Files: type "open folder" and then use Ctrl+C to copy, Ctrl+X to cut and Ctrl+V to paste.
  To rename, cut a file and paste it in the same folder.
  Everywhere else Ctrl+C clears what you typed, or stops a running command.

Look-only mode: Security \u203a More. Everybody can look, but changes ask for the admin password.
  Type "unlock" to allow changes for 5 minutes and "lock" to lock again.

Lock-out guard: j++ refuses to block remote login (SSH, port 22) or to remove the last admin.
  The Linux shell (L) is not guarded.

Theme: type "theme" to choose round or square corners, or simple colours. PuTTY can only draw
  round corners when its font has them (Window > Appearance), like DejaVu Sans Mono.

Mouse: click selects, double click opens. Type "mouse off" if your terminal (like PuTTY) works
  better without it. With the mouse on, hold Shift to select text for copying.

Marks:  \u2020 asks first.  \u2021 can't be undone: you type the name to go ahead.
        soon: not built yet in this version; it shows the Linux command.

Undo: changes made in j++ (services, sites, settings files, software, files, fixes) can be undone
  with "undo". Everything is listed in Security \u203a History.
""")


def check():
    ok, problems, disk, mem = system.health()
    if ok:
        print(f"All good {S['dot']} Disk {disk}% {S['dot']} Memory {mem}%")
    else:
        print("; ".join(p["text"] for p in problems) +
              f" {S['dot']} Disk {disk}% {S['dot']} Memory {mem}%")
    return 0 if ok else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V"):
        print(f"j++ {__version__}")
        return 0
    if argv and argv[0] in ("--help", "-h"):
        print("j++: a plain-English home screen for your Debian server.\n\n"
              "  j++            open j++\n  j++ --check    print the status bar and exit\n"
              "  j++ --version  show the version\n\nInside j++, type help.")
        return 0
    if argv and argv[0] == "--check":
        return check()
    if os.environ.get("JPP_RUNNING"):
        print("j++ is already open. Type exit to go back to it.")
        return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("j++ needs a terminal. Try j++ --check for a one-line status.")
        return 1
    os.environ.setdefault("ESCDELAY", "50")
    terminal = theme.ask_terminal()
    term = os.environ.get("TERM", "")
    os.environ["TERM"] = theme.better_term(term)            # only for j++'s own screens

    def run(scr):
        if term:
            os.environ["TERM"] = term
        try:
            app = App(scr, terminal)
            if terminal.kind == "putty" and terminal.utf8 and "putty" not in app.settings.get("look", {}):
                app.pick_look(first=True)
            app.buf = terminal.typed
            app.loop()
        except SystemExit:
            pass
    curses.wrapper(run)
    print("Bye from j++. Type j++ to open it again.")
    return 0
