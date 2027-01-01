"""j++ itself: its version, updates, settings for another server, the manual, and how to remove it."""
import glob
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from . import __version__, history, manual, report, servers, system
from .steps import Put, Run, action, carry_out, guided, q, read, table

HOME_PAGE, NEWEST = "https://github.com/jeswinjabez/jpp-linux", "https://api.github.com/repos/jeswinjabez/jpp-linux/releases/latest"
LISTS = {"servers": "/etc/jpp/servers.json", "questions": "/etc/jpp/database-questions.json"}
MINE = os.path.expanduser("~/.config/jpp/settings.json")
ERRORS = os.path.join(history.DIR, "errors.log")
# Downloads the package as admin, into a folder where nobody else can write, and compares its checksum.
FETCH = """import hashlib, os, sys, urllib.request
url, want, to = sys.argv[1:]
os.makedirs(os.path.dirname(to), mode=0o755, exist_ok=True)
with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jpp"}), timeout=60) as r:
    data = r.read(100 << 20)
if hashlib.sha256(data).hexdigest() != want:
    sys.exit("The file isn't the one that GitHub has: its checksum is wrong.")
with open(to, "wb") as f:
    f.write(data)
"""


def number(version):
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def newest():
    """What GitHub says about the newest release: {"version", "url", "sha", "news"}. Raises OSError or ValueError."""
    with urllib.request.urlopen(urllib.request.Request(NEWEST, headers={"User-Agent": "jpp", "Accept": "application/vnd.github+json"}), timeout=20) as r:
        data = json.load(r)
    asset = next((a for a in data.get("assets", []) if re.fullmatch(r"jpp_[\d.]+_all\.deb", a["name"])), {})
    return {"version": data["tag_name"].lstrip("v"), "url": asset.get("browser_download_url", ""), "sha": (asset.get("digest") or "").removeprefix("sha256:"), "news": data.get("body") or ""}


def from_apt():
    """The version the software sources have, when j++ comes from one."""
    _, out = system.run(["env", "LC_ALL=C", "apt-cache", "policy", "jpp"])
    found = re.search(r"Candidate: (\d[\d.]*)", out)
    return found.group(1) if found and re.search(r"(?m)^\s+\d+ https?://", out) else None


@action("own.version")
def version(ui, target=None):
    made = time.strftime("%d %b %Y", time.localtime(os.path.getmtime(__file__)))
    ui.page("j++", str(table([("Version", __version__), ("From", made), ("Comes from", "a software source, with the usual updates" if from_apt() else "a package. Type: update j++"), ("Python", sys.version.split()[0]), ("License", "Apache 2.0: free to use, change and share"), ("Website", HOME_PAGE)])))


@action("own.news")
def news(ui, target=None):
    for path in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "CHANGELOG.md"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "CHANGELOG.md")):
        if os.path.exists(path):
            with open(path) as f:
                text = f.read()
            ui.page("What is new in j++", re.sub(r"\*\*|`", "", re.sub(r"^# .*\n+", "", text)))
            return
    ui.say(f"The list isn't in this package. It is at {HOME_PAGE}/releases")


@action("own.update")
def update(ui, target=None):
    ui.ready()
    there = from_apt()
    if there and number(there) > number(__version__):
        plan, new, text = [Run("DEBIAN_FRONTEND=noninteractive apt-get install -yq --only-upgrade jpp", timeout=600)], there, ""
    else:
        ui.say("Asking GitHub for the newest version...")
        try:
            found = newest()
        except urllib.error.HTTPError as e:
            ui.say("There is no release on GitHub yet." if e.code == 404 else f"GitHub answers with error {e.code}. Try it later.", bad=True)
            return
        except (OSError, ValueError, KeyError) as e:
            ui.say(f"GitHub doesn't answer: {system.no_answer(e) if isinstance(e, OSError) else e}", bad=True)
            return
        new, text = found["version"], found["news"]
        if number(new) <= number(__version__):
            ui.say(f"This is the newest j++, {__version__}." if number(new) == number(__version__) else f"This is j++ {__version__}. The newest one on GitHub is {new}.")
            return
        if not found["url"] or not found["sha"]:
            ui.say(f"Version {new} is out, but without a package. Look at {HOME_PAGE}/releases", bad=True)
            return
        file = f"/var/cache/jpp/jpp_{new}_all.deb"
        plan = [Run(["python3", "-I", "-c", FETCH, found["url"], found["sha"], file], show=f"download {found['url']} and compare its checksum", timeout=180, explain=lambda out: out.strip().splitlines()[-1] if out.strip() else None),
                Run(f"DEBIAN_FRONTEND=noninteractive apt-get install -yq {q(file)}", timeout=600), Run(f"rm -f {q(file)}", fine=True)]
    first = [ln.strip("-*# ").replace("**", "") for ln in text.splitlines() if ln.strip()][:8]
    if carry_out(ui, f"Update j++ from {__version__} to {new}?", plan, f"j++ {new} is installed", [*first, "", "Your settings stay. j++ starts again afterwards."], undoable=False):
        again = getattr(ui, "begin_again", None)
        if again:
            again(f"This is j++ {new} now.")


# ---------- settings ----------

def collect(ui):
    """Everything that makes sense on another server too. No passwords, no keys."""
    try:
        with open(MINE) as f:
            mine = json.load(f)
    except (OSError, ValueError):
        mine = {}
    out = {"jpp": __version__, "mine": {k: v for k, v in mine.items() if k not in ("window", "small")}}
    for name, path in LISTS.items():
        try:
            out[name] = json.loads(read(ui, path) or "")
        except ValueError:
            pass
    return out


def in_words(data):
    mine = data.get("mine") or {}
    rows = [("Your own settings", ", ".join(k for k in mine if k != "favorites") or "the usual ones"), ("Favorites", str(len(mine.get("favorites") or [])))]
    if data.get("servers"):
        rows.append(("List of servers", ", ".join(str(s.get("name")) for s in data["servers"])[:80]))
    if data.get("questions"):
        rows.append(("Questions to databases", str(len(data["questions"]))))
    return rows


def right(data):
    """Is this really a file with settings of j++? It can come from somebody else."""
    if not isinstance(data, dict) or not isinstance(data.get("jpp"), str) or not isinstance(data.get("mine", {}), dict):
        return False
    return all(isinstance(s, dict) and re.fullmatch(r"[\w.-]{1,64}", str(s.get("name", ""))) and re.fullmatch(r"[\w.:-]{1,253}", str(s.get("host", ""))) and not str(s["host"]).startswith("-") and re.fullmatch(r"[\w.-]{1,64}", str(s.get("user", "root")))
               and str(s.get("port", 22)).isdigit() and isinstance(s.get("groups", []), list) for s in data.get("servers") or [])


def joined(old, new, key="name"):
    """Both lists together. What is there already stays as it is."""
    have = {x.get(key) for x in old if isinstance(x, dict)}
    return [*old, *(x for x in new if x.get(key) not in have)]


@action("own.save")
@guided("Save the settings of j++ to a file", "Which file")
def save(ui, w, target=None, **said):
    usual = os.path.join(os.path.expanduser("~"), time.strftime("jpp-settings-%Y-%m-%d.json"))
    path = os.path.expanduser(w.ask("Which file", "Where to?", usual, given=said.get("path") or target, check=lambda t: None if os.path.isdir(os.path.dirname(os.path.abspath(os.path.expanduser(t)))) else "There is no such folder."))
    data = collect(ui)
    carry_out(ui, "Save the settings of j++?", [Put(path, json.dumps(data, indent=1) + "\n", "600", root=False)], f"The settings are in {path}. On another server type: use settings of j++ from a file",
              [f"{a}: {b}" for a, b in in_words(data)] + ["Passwords, keys, backups and alerts aren't in it."])


@action("own.load")
@guided("Use settings of j++ from a file", "Which file")
def load(ui, w, target=None, **said):
    path = w.path("Which file", "Which file?", "file", given=said.get("path") or target)
    try:
        data = json.loads(read(ui, path) or "")
    except ValueError:
        data = None
    if not right(data):
        ui.say("This file has no settings of j++.", bad=True)
        return
    try:
        with open(MINE) as f:
            mine = json.load(f)
    except (OSError, ValueError):
        mine = {}
    new = {**mine, **{k: v for k, v in data.get("mine", {}).items() if k in KEYS}}
    new["favorites"] = joined_pins(mine.get("favorites") or [], (data.get("mine") or {}).get("favorites") or [])
    plan = [Put(MINE, json.dumps(new, indent=2), "600", root=False)]
    for name, file in LISTS.items():
        if isinstance(data.get(name), list):
            try:
                old = json.loads(read(ui, file) or "[]")
            except ValueError:
                old = []
            both = joined(old, data[name])
            if both != old:
                plan.append(Put(file, json.dumps(both, indent=2) + "\n", "644"))
    if carry_out(ui, "Use these settings?", plan, "The settings are in use. Some show after you open j++ again", [f"{a}: {b}" for a, b in in_words(data)] + ["What is in your lists already stays."]):
        if isinstance(getattr(ui, "settings", None), dict):
            ui.settings.update(new)


KEYS = ("always_ask", "mouse", "look", "browser", "folders")


def joined_pins(old, new):
    return [*old, *(x for x in new if x not in old)][:50]


@action("own.send")
@guided("Copy the settings of j++ to another server", "Which servers")
def send(ui, w, target=None, **said):
    chosen = servers.pick(ui, w, said.get("server") or target)
    chosen = [s for s in chosen if s["host"]]
    data = collect(ui)
    body = json.dumps(data)
    script = f"command -v j++ >/dev/null || {{ echo 'j++ is not installed there'; exit 1; }}; printf %s {q(body)} | j++ --take-settings"
    results = servers.everywhere(ui, "Copy the settings of j++ there?", chosen, script, False, 60, "j++ --take-settings   (your settings are sent to it over SSH)", [f"{a}: {b}" for a, b in in_words(data)] + ["Passwords, keys, backups and alerts don't go along. What is there already stays."])
    return results


def background(argv):
    """j++ --take-settings: settings from another server, on the standard input. The list of servers needs an admin."""
    try:
        data = json.loads(sys.stdin.read(4 << 20))
    except ValueError:
        data = None
    if not right(data):
        print("These are no settings of j++.")
        return 1

    class Quiet:
        settings = {}

        def capture(self, cmd, root=False, input_text=None, timeout=60, look=False):
            import subprocess
            p = subprocess.run((["sudo", "-n"] if root and os.geteuid() else []) + list(cmd), input=input_text, capture_output=True, text=True, timeout=timeout)
            return p.returncode, p.stdout + p.stderr
    ui = Quiet()
    try:
        with open(MINE) as f:
            mine = json.load(f)
    except (OSError, ValueError):
        mine = {}
    mine.update({k: v for k, v in data["mine"].items() if k in KEYS})
    mine["favorites"] = joined_pins(mine.get("favorites") or [], data["mine"].get("favorites") or [])
    os.makedirs(os.path.dirname(MINE), exist_ok=True)
    with open(MINE + ".new", "w") as f:
        json.dump(mine, f, indent=2)
    os.replace(MINE + ".new", MINE)
    print("Your settings are there.")
    for name, path in LISTS.items():
        if not isinstance(data.get(name), list):
            continue
        try:
            with open(path) as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = []
        both = joined(old, data[name])
        if both == old:
            continue
        code, out = ui.capture(["sh", "-c", f"mkdir -p /etc/jpp && cat > {path}.new && chmod 644 {path}.new && mv {path}.new {path}"], root=True, input_text=json.dumps(both, indent=2) + "\n")
        print({"servers": "The list of servers", "questions": "The questions to databases"}[name] + (" is there too." if name == "servers" else " are there too.") if code == 0 else f"{path} needs an admin without a password question (sudo).")
    return 0


# ---------- help ----------

@action("own.manual")
def show_manual(ui, target=None):
    ui.page("The manual of j++", manual.text())


def remember_error(text):
    """A mistake in j++ itself: kept for "report a problem with j++". Nothing is sent anywhere."""
    try:
        os.makedirs(history.DIR, mode=0o700, exist_ok=True)
        old = ""
        if os.path.exists(ERRORS):
            with open(ERRORS, errors="replace") as f:
                old = f.read()[-20000:]
        with open(ERRORS, "w") as f:
            f.write(old + time.strftime("== %Y-%m-%d %H:%M:%S") + f"  j++ {__version__}\n{text.strip()}\n\n")
    except OSError:
        pass


@action("own.bug")
def bug(ui, target=None):
    try:
        with open(ERRORS, errors="replace") as f:
            errors = f.read()
    except OSError:
        errors = ""
    last = errors.rsplit("== ", 1)[-1].strip() if errors else ""
    debian = (read(ui, "/etc/debian_version") or "?").strip()
    text = f"j++ {__version__}, Debian {debian}, {os.uname().machine}, Python {sys.version.split()[0]}, TERM={os.environ.get('TERM', '')}"
    ui.page("Tell the makers about a problem", f"Write it at:\n\n    {HOME_PAGE}/issues/new\n\nj++ sends nothing by itself. Everybody can read what you write there, so leave out names, addresses and passwords.\n\n## What helps\n\n1. What did you type or click?\n2. What happened?\n3. What should have happened?\n\n"
            f"## Copy this too\n\n{text}\n\n" + (f"## The last mistake in j++ itself\n\n{report.redact(last)}" if last else "j++ itself made no mistake that it noticed."))


# ---------- removing it ----------

def needs_it():
    """Jobs of this server that call j++, in plain words."""
    out = []
    for path in sorted(glob.glob("/etc/systemd/system/jpp-*.service")):
        try:
            with open(path) as f:
                text = f.read()
        except OSError:
            continue
        name = os.path.basename(path)[:-8]
        script = re.search(r"/etc/jpp/jobs/[\w.-]+\.sh", text)
        if script and "/usr/bin/j++" not in text:
            ok = os.path.exists(script.group(0))
            try:
                with open(script.group(0)) as f:
                    text += f.read()
            except OSError:
                text += "/usr/bin/j++" if ok else ""
        if "/usr/bin/j++" in text:
            words = re.search(r"(?m)^Description=(.*)$", text)
            out.append((name, words.group(1) if words else name))
    return out


@action("own.remove")
@guided("Remove j++ from this server", "What")
def remove(ui, w, target=None, **said):
    what = w.pick("What", [("remove", "Only the program. What it set up goes on, and its settings stay"), ("purge", "The program, its settings, and the jobs that only work with it")])
    rest = needs_it()
    lines = ["Websites, databases, people and files stay as they are."]
    if what == "purge":
        lines += ["Also removed: the list of servers, the roles, the alerts and the plans for backups. Backups that were made stay in their folders.", "Keys of encrypted disks, and passwords that websites and other programs use, stay in /etc/jpp."]
        if rest:
            lines += ["These jobs go, because they need j++:", *[f"  {words}" for _, words in rest[:10]]]
    elif rest:
        lines += ["These need j++ itself, so they rest until it is back:", *[f"  {words}" for _, words in rest[:10]]]
    if not ui.confirm("Remove j++?", [*lines, "", f"This runs: sudo apt-get {what} jpp"], 2, "j++"):
        return
    code = ui.interactive(f"apt-get {what} -y jpp", root=True, wait=False)
    if code:
        ui.say("apt didn't remove it. The reason was on the screen just now.", bad=True)
        return
    print("j++ is removed. To get it back: " + HOME_PAGE)
    raise SystemExit(0)

