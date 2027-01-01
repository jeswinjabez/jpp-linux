"""Backups and snapshots.

A backup is a set of folders and databases, copied by rsync to a dated folder. Files that didn't
change are shared with the backup before it, so many backups take little room and every one of
them is complete. systemd starts them, as: j++ --backup NAME
"""
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import time

from . import folders, history, places, system
from .jobs import ask_when
from .steps import (ACTIONS, SELF, Put, Run, absolute, action, carry_out, guided, is_host, is_name, is_number, is_person, is_port, lines_of, look,
                    need, q, table, there)
from .things import Thing

SETS = "/etc/jpp/backups"
TO = "/var/backups/jpp"
STATUS = "/var/lib/jpp/backups"
UNITS = "/etc/systemd/system"
STAMP = re.compile(r"\d{4}-\d\d-\d\d_\d{4,6}")
IMPORTANT = ["/etc", "/home", "/root", "/srv", "/var/www", "/opt", "/usr/local", "/var/spool/cron", "/var/lib/docker/volumes", "/var/lib/containers/storage/volumes"]
NEVER = ["/proc", "/sys", "/dev", "/run", "/tmp", "/var/tmp", "/lost+found", "/swapfile*", "/var/backups/jpp", "/var/cache/apt/archives", "*/.cache"]
# A snapshot is the system without people's data, so going back never loses their work.
NOT_SYSTEM = NEVER + ["/home", "/srv", "/var/www", "/mnt", "/media", "/var/lib/mysql", "/var/lib/postgresql", "/var/lib/redis", "/var/lib/docker", "/var/lib/containers", "/var/log", "/var/spool", "/var/mail", "/var/lib/jpp",
                      "/root/.local/share/jpp", "/data", "/boot/efi", "/snap", "/var/lib/libvirt/images"]
SNAPSHOTS = {"name": "snapshots", "kind": "system", "folders": ["/"], "databases": False, "to": TO, "keep": 10, "words": "when you ask for it", "away": None}


def sets():
    """Every backup that was set up."""
    found = []
    for path in sorted(glob.glob(f"{SETS}/*.json")):
        try:
            with open(path) as f:
                found.append(json.load(f))
        except (OSError, ValueError):
            pass
    return found


def stamp_of(name):
    """When the note about the last run was written, so a new one can be told from an old one."""
    try:
        return os.stat(f"{STATUS}/{name}.json").st_mtime_ns
    except OSError:
        return 0


def status(name):
    """How the last run went: {"time", "ok", "message", "size", "took"}, or {}."""
    try:
        with open(f"{STATUS}/{name}.json") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# ---------- the backup itself. This part runs by itself, as admin, without a screen ----------

class Trouble(Exception):
    pass


def shell(cmd, fine=(0,), **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C.UTF-8"), **kw)
    if p.returncode not in fine:
        raise Trouble((p.stderr.strip() or p.stdout.strip() or f"{cmd[0]} stopped with code {p.returncode}")[-1500:])
    return p.stdout


def databases_to(folder):
    """Every database as a file of its own. Returns their names."""
    from . import databases as d
    names = []
    for service in d.here():
        if service == "redis-server" or system.is_active(service) != "active":
            continue
        db = d.Postgres(service) if service == "postgresql" else d.MySql(service)
        question = "SHOW DATABASES;" if db.kind == "mysql" else "SELECT datname FROM pg_database WHERE NOT datistemplate;"
        p = subprocess.run(db.cmd(), input=question, capture_output=True, text=True)
        if p.returncode != 0:
            raise Trouble(f"{db.name} didn't answer: {p.stderr.strip()[-300:]}")
        for name in p.stdout.split("\n"):
            if name and name.lower() not in d.SYSTEM:
                os.makedirs(folder, mode=0o700, exist_ok=True)
                shell(["bash", "-c", f"set -o pipefail; umask 077; ({db.dump_line(name)}) | gzip > {q(folder + '/' + db.kind + '-' + name + '.sql.gz')}"])
                names.append(name)
    return names


def dated(folder):
    """The finished backups in a folder, oldest first."""
    return sorted(n for n in os.listdir(folder) if STAMP.fullmatch(n)) if os.path.isdir(folder) else []


def make(s, label=""):
    """Make one backup now. Returns (name of the dated folder, message)."""
    home = os.path.join(s["to"], s["name"])
    os.makedirs(home, mode=0o700, exist_ok=True)
    os.chmod(home, 0o700)
    for left in glob.glob(f"{home}/*.partial"):
        shutil.rmtree(left, ignore_errors=True)
    while os.path.exists(f"{home}/{time.strftime('%Y-%m-%d_%H%M%S')}"):
        time.sleep(0.2)
    before, stamp = dated(home), time.strftime("%Y-%m-%d_%H%M%S")
    new = f"{home}/{stamp}.partial"
    os.makedirs(f"{new}/files", mode=0o700)
    size, warn = 0, ""
    folders = [f for f in s["folders"] if os.path.exists(f)]
    try:
        if folders:
            out = NOT_SYSTEM if s.get("kind") == "system" else NEVER
            cmd = ["rsync", "-aHAX", "--numeric-ids", "--relative", "--stats", "--delete", *[f"--exclude={x}" for x in out + [s["to"]]]]
            if s.get("kind") == "system":
                cmd.append("--one-file-system")
                folders += [m for m in ("/usr", "/var", "/boot", "/opt") if os.path.ismount(m)]
            if before:
                cmd.append(f"--link-dest={home}/{before[-1]}/files")
            p = subprocess.run(cmd + folders + [f"{new}/files/"], capture_output=True, text=True, errors="replace", env=dict(os.environ, LC_ALL="C.UTF-8"))
            if p.returncode == 11 or "No space left" in p.stderr:
                raise Trouble("The disk for the backups is full. Type: delete old backups")
            if p.returncode == 23:
                warn = "Some files couldn't be read: " + "; ".join(p.stderr.strip().splitlines()[:3])[:300]
            elif p.returncode not in (0, 24):
                raise Trouble(p.stderr.strip()[-1000:] or f"rsync stopped with code {p.returncode}")
            m = re.search(r"Total file size: ([\d,]+)", p.stdout)
            size = int(m.group(1).replace(",", "")) if m else 0
        names = databases_to(f"{new}/databases") if s.get("databases") else []
        size += sum(os.path.getsize(f) for f in glob.glob(f"{new}/databases/*"))
        with open(f"{new}/packages.txt", "w") as f:
            f.write(subprocess.run(["dpkg", "--get-selections"], capture_output=True, text=True).stdout)
        with open(f"{new}/info.json", "w") as f:
            json.dump({"time": time.time(), "size": size, "folders": folders, "databases": names, "label": label, "server": socket.gethostname()}, f)
        os.rename(new, f"{home}/{stamp}")
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise
    for old in dated(home)[:-max(1, int(s.get("keep", 14)))]:
        shutil.rmtree(f"{home}/{old}", ignore_errors=True)
    text = f"{system.gigabytes(size)} saved"
    away = s.get("away")
    if away:
        ssh = ssh_to(away["port"])
        place = f"{away['folder'].rstrip('/')}/{socket.gethostname()}/{s['name']}"
        try:
            shell(ssh.split() + [f"{away['user']}@{away['host']}", f"mkdir -p {q(place)}"])
            copy = ["--numeric-ids", "--delete", "-e", ssh, home + "/", f"{away['user']}@{away['host']}:{place}/"]
            try:                      # fake-super: who owns a file is kept there too, without being root there
                shell(["rsync", "-aHAX", "-M--fake-super", *copy], fine=(0, 24))
            except Trouble as e:
                if "attr" not in str(e):
                    raise
                shell(["rsync", "-aH", *copy], fine=(0, 24))
            text += f", also on {away['host']}"
        except Trouble as e:
            raise Trouble(f"The backup here is fine, but the copy to {away['host']} didn't work: {e}")
    return stamp, text + (f". {warn}" if warn else "")


def background(argv):
    """j++ --backup NAME: what systemd starts. Returns the exit code."""
    name = argv[0] if argv else ""
    label = argv[1] if len(argv) > 1 else ""
    s = SNAPSHOTS if name == "snapshots" else next((x for x in sets() if x["name"] == name), None)
    if not s:
        print(f"There's no backup called {name}.")
        return 1
    start = time.time()
    try:
        stamp, text = make(s, label)
        note = {"time": start, "ok": True, "message": text, "stamp": stamp, "took": round(time.time() - start)}
    except (Trouble, OSError) as e:
        note = {"time": start, "ok": False, "message": str(e), "took": round(time.time() - start)}
    os.makedirs(STATUS, mode=0o755, exist_ok=True)
    old = status(name)
    note["good"] = start if note["ok"] else old.get("good", 0)
    with open(f"{STATUS}/{name}.new", "w") as f:
        json.dump(note, f)
    os.chmod(f"{STATUS}/{name}.new", 0o644)
    os.replace(f"{STATUS}/{name}.new", f"{STATUS}/{name}.json")        # whole at once: j++ may be reading it
    print(note["message"])
    return 0 if note["ok"] else 1


# ---------- set up ----------

def set_up(ui, what=None, path=None):
    """Ask what, when and where, and set it up."""
    _new(ui, path, chosen=what)


@action("backup.new")
@guided("Set up a backup", "What", "How often", "Time", "Where", "How many", "Name")
def _new(ui, w, target=None, **said):
    words, folders, kind, dbs = getattr(ui, "typed", "").lower(), [], "files", False
    path = said.get("path") or target
    from .databases import here
    has_db = [s for s in here() if s != "redis-server"]
    what = w.pick("What", [("important", "What matters   settings, homes, websites, containers" + (", databases" if has_db else "")), ("folders", "Folders that I choose"), ("databases", "Only the databases"), ("all", "The whole server")],
                  given=said.get("chosen") or ("folders" if path else None))
    if what == "important":
        folders, dbs = [f for f in IMPORTANT if os.path.isdir(f)], bool(has_db)
    elif what == "all":
        folders, dbs = ["/"], bool(has_db)
    elif what == "databases":
        if not has_db:
            ui.say("There's no database server here. Type: install a database", bad=True)
            return
        dbs = True
    else:
        given = absolute(path) if path and not there(path) else None
        text = w.ask("Folders", "Which folders? With a space between them:", given=given, check=lambda t: next((there(x) for x in t.split() if there(x)), None))
        folders = [text] if os.path.exists(text) else [absolute(x) for x in text.split()]
    when = ask_when(w, "day" if re.search(r"every (night|day)", words) or what == "databases" else None)
    disks = [r for r in _other_disks()]
    where = w.pick("Where", [(TO, f"On this server, in {TO}")] + [(f"{d}/jpp-backups", f"On the other disk, in {d}/jpp-backups   ({system.gigabytes(n)} free)") for d, n in disks] + [("other", "In another folder")])
    if where == "other":
        where = absolute(w.ask("Folder", "Which folder?", check=lambda t: None if t.startswith("/") and " " not in t else "Give a whole path without spaces, starting with /"))
    inside = next((f for f in folders if f != "/" and (where + "/").startswith(f.rstrip("/") + "/")), None)
    if inside:
        ui.say(f"{where} is inside {inside}, which is in the backup. Choose another place.", bad=True)
        return
    keep = w.ask("How many", "How many backups do you want to keep?", "14", check=is_number(1, 400))
    taken = [s["name"] for s in sets()] + ["snapshots"]
    guess = {"important": "server", "all": "whole-server", "databases": "databases"}.get(what) or re.sub(r"[^a-z0-9_-]", "-", os.path.basename(folders[0].rstrip("/")).lower()) or "files"
    name = w.ask("Name", "Name for this backup:", guess if guess not in taken else "", check=lambda t: is_name(t) or (f"There's already a backup called {t}." if t in taken else None))
    if not need(ui, "rsync", "rsync copies only what changed, so backups are quick and small.", "rsync"):
        return
    s = {"name": name, "kind": kind, "folders": folders, "databases": dbs, "to": where, "keep": int(keep), "words": when.words, "calendar": when.calendar, "away": None}
    service = (f"# Made with j++.\n[Unit]\nDescription=Backup {name} (made with j++)\nAfter=network-online.target\nWants=network-online.target\nStartLimitIntervalSec=0\n\n[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\n"
               f"ExecStart={SELF} --backup {name}\n")
    timer = f"# Made with j++.\n# When: {when.words}\n[Unit]\nDescription=Starts the backup {name}\n\n[Timer]\nOnCalendar={when.calendar}\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n"
    lines = [f"Saved {when.words}: {', '.join(folders + (['all databases'] if dbs else []))}.", f"The last {keep} are kept in {where}/{name}. Files that didn't change take no extra room."]
    if where == TO:
        lines.append("They are on this server itself. If its disk breaks, they are gone too. Next, type: copy backups to another server")
    refresh = "systemctl daemon-reload"
    if carry_out(ui, f"Set up the backup {name}?", [Put(f"{SETS}/{name}.json", json.dumps(s, indent=2) + "\n", "644"), Put(f"{UNITS}/jpp-backup-{name}.service", service, "644"), Put(f"{UNITS}/jpp-backup-{name}.timer", timer, "644"),
                                                    Run(refresh, undo=refresh), Run(f"systemctl enable --now jpp-backup-{name}.timer", undo=f"systemctl disable --now jpp-backup-{name}.timer")], f"The backup {name} runs {when.words}.", lines):
        if ui.choose("Make the first backup now?", ["Yes, now", "No, wait for the first time"]) == 0:
            run_now(ui, name)


def _other_disks():
    from .upkeep import filesystems
    return [(r[6], r[4]) for r in filesystems() if r[6] not in ("/", "/boot", "/boot/efi", "/home", "/var", "/usr", "/tmp", "/srv", "/opt") and r[4] > 1e9 and r[1] in ("ext4", "xfs", "btrfs", "ext3", "nfs", "nfs4", "cifs", "zfs")]


def pick(ui, w, given=None, name="Which backup"):
    rows = sets()
    if len(rows) == 1 and not given:
        given = rows[0]["name"]
    texts = lines_of([(s["name"], s["words"], last_words(s["name"])) for s in rows])
    n = w.pick(name, list(zip([s["name"] for s in rows], texts)), given=given, empty="There's no backup yet. Type: set up a backup")
    return next(s for s in rows if s["name"] == n)


def last_words(name):
    st = status(name)
    if not st:
        return "never ran yet"
    when = time.strftime("%d %b %H:%M", time.localtime(st["time"]))
    return f"last {when}, {st['message'][:80]}" if st["ok"] else f"FAILED {when}: {st['message'][:80]}"


def times(ui, s):
    """[(folder, seconds, size, label)] of the finished backups, newest first."""
    home = f"{s['to']}/{s['name']}"
    ok, out = look(ui, "sh", "-c", f"for f in {q(home)}/*/info.json; do echo \"$f\"; cat \"$f\"; echo; done", root=True)
    rows, lines = [], out.splitlines()
    for a, b in zip(lines[::2], lines[1::2]):
        try:
            d = json.loads(b)
            rows.append((os.path.dirname(a), d["time"], d["size"], d.get("label", "")))
        except (ValueError, KeyError, TypeError):
            pass
    return sorted(rows, key=lambda r: -r[1])


def day(seconds):
    return time.strftime("%a %d %b %Y %H:%M", time.localtime(seconds))


def how_many(rows):
    return "1 copy" if len(rows) == 1 else f"{len(rows)} copies"


def copy_thing(name, t):
    """One of the saved copies of a backup, or one snapshot. t is a line of times()."""
    return Thing("copy", t[0], title=("Snapshot of " if name == "snapshots" else f"{name}, ") + time.strftime("%d %b %H:%M", time.localtime(t[1])), of=name, when=t[1], size=t[2], label=t[3])


def file_thing(path, size=0, when=0):
    """A backup that is one file, made by hand."""
    if path.startswith(f"{TO}/databases/"):
        from .databases import backup_thing
        return backup_thing(path)
    return Thing("saved", path, title=os.path.basename(path), size=size, when=when)


@action("backup.copies")
@guided("What is kept", "Which backup")
def copies(ui, w, target=None, **said):
    rows = [(s["name"], s["words"], times(ui, s)) for s in sets() + [SNAPSHOTS]]
    if target in [r[0] for r in rows if not r[2]]:
        ui.say(f"Nothing is kept of {target} yet. Type: back up now")
        return
    rows = [r for r in rows if r[2]]
    name = w.pick("Which backup", list(zip([r[0] for r in rows], lines_of([(n, a, how_many(t)) for n, a, t in rows]))), given=target or (rows[0][0] if len(rows) == 1 else None),
                  empty="Nothing is saved yet. Type: set up a backup, or: take a snapshot")
    folders.listed(ui, copies_view(next(s for s in sets() + [SNAPSHOTS] if s["name"] == name)))


def kept(ui, w, target=None):
    """One saved copy: (its folder or file, what it is called). Choose it, or take the one that was given."""
    rows = [(t[0], (s["name"], day(t[1]), system.gigabytes(t[2]), t[3])) for s in sets() + [SNAPSHOTS] for t in times(ui, s)]
    ok, out = look(ui, "find", f"{TO}/once", "-maxdepth", "1", "-type", "f", "-printf", "%T@ %s %p\n", root=True)
    rows += [(p, (os.path.basename(p), day(float(t)), system.gigabytes(int(n)), "made by hand")) for t, n, p in sorted((ln.split(" ", 2) for ln in out.splitlines() if re.match(r"[\d.]+ \d+ /", ln)), reverse=True)]
    path = w.pick("Which one", list(zip([p for p, _ in rows], lines_of([r for _, r in rows]))), given=target, empty="Nothing is saved yet.")
    row = next(r for p, r in rows if p == path)
    return path, f"{row[0]}, {row[1]}" if row[3] != "made by hand" else row[0]


@action("backup.size")
@guided("Size and date of a backup", "Which one")
def size_and_date(ui, w, target=None, **said):
    path, name = kept(ui, w, target)
    ui.say("Counting...")
    ok, out = look(ui, "sh", "-c", f"stat -c %Y {q(path)}; find {q(path)} -type f -printf x | wc -c; du -sB1 {q(path)} | cut -f1; find {q(path)} -type f -links 1 -printf '%s\n' | awk '{{n+=$1}} END{{printf \"%d\", n}}'", root=True, timeout=600)
    n = [int(x) for x in out.split() if x.isdigit()]
    if len(n) < 4:
        ui.fail("I couldn't look at it", out)
        return
    file = os.path.isfile(path) or path.endswith(".gz")
    ui.page("Size and date", table([("What", name), ("Made on", day(n[0])), ("Size", system.gigabytes(n[2]))] + ([] if file else [("Files", str(n[1])), ("Only in this one", system.gigabytes(n[3]) + "   (comes free when it is deleted)")]) + [("Where", path)]),
            things=Thing("saved", path, title=name) if file else Thing("copy", path, title=name, of=os.path.basename(os.path.dirname(path))))


@action("backup.export")
@guided("Copy a backup elsewhere", "Which one", "Into which folder")
def export(ui, w, target=None, **said):
    path, name = kept(ui, w, target)
    others = _other_disks()
    folder = absolute(w.path("Into which folder", f"Into which folder? Best on another disk{', like ' + others[0][0] if others else ''}:", "folder"))
    file = path.endswith(".gz")
    to = os.path.join(folder, os.path.basename(path) if file else f"{os.path.basename(os.path.dirname(path))}-{os.path.basename(path)}.tar.gz")
    if os.path.exists(to):
        ui.say(f"{to} is there already.", bad=True)
        return
    same = os.path.exists(TO) and os.stat(folder).st_dev == os.stat(TO).st_dev
    cmd = f"cp -a {q(path)} {q(to)}" if file else f"umask 077; tar --acls --xattrs -czf {q(to)} -C {q(os.path.dirname(path))} {q(os.path.basename(path))}"
    carry_out(ui, f"Copy it to {folder}?", [Run(cmd, undo=f"rm -f {q(to)}", timeout=None)], f"A copy of {name} is in {to}.", ["That folder is on the same disk. When the disk breaks, both are gone."] if same else [])


@action("backup.delete")
@guided("Delete one backup", "Which one")
def delete_one(ui, w, target=None, **said):
    path, name = kept(ui, w, target)
    home = os.path.dirname(path)
    if not path.startswith("/") or path.count("/") < 3 or not (STAMP.fullmatch(os.path.basename(path)) or home == f"{TO}/once"):
        ui.say("That doesn't look like a backup that j++ made, so I leave it.", bad=True)
        return
    ok, out = look(ui, "find", home, "-mindepth", "1", "-maxdepth", "1", root=True)
    newest = home != f"{TO}/once" and out.split() and path == max(out.split())
    carry_out(ui, "Delete this backup?", [Run(f"rm -rf -- {q(path)}", timeout=None)], f"{name} is deleted.", [f"{name}: {path}"] + (["Careful: this is the newest one."] if newest else ["The other ones stay complete."]) + ["This can't be undone."],
              level=2, name=os.path.basename(path))


@action("backup.unfile")
@guided("Restore a backup made by hand", "Which file", "Into which folder")
def unfile(ui, w, target=None, **said):
    ok, out = look(ui, "find", f"{TO}/once", "-maxdepth", "1", "-type", "f", "-name", "*.tar.gz", root=True)
    path = w.pick("Which file", [(f, os.path.basename(f)) for f in sorted(out.split(), reverse=True)], given=target, empty="There are no backups that were made by hand.")
    ok, names = look(ui, "sh", "-c", f"tar -tzf {q(path)} | head -1", root=True)
    first = names.strip().split("/")[0]
    folder = absolute(w.path("Into which folder", f"Put {first} into which folder?", "folder"))
    to = os.path.join(folder, first)
    if not first or os.path.exists(to):
        ui.say(f"{to} is there already. Rename it first, or choose another folder." if first else "There's nothing in that file.", bad=True)
        return
    carry_out(ui, f"Put {first} back in {folder}?", [Run(f"tar --acls --xattrs -xzf {q(path)} -C {q(folder)}", undo=f"rm -rf {q(to)}", timeout=None)], f"{to} is back, as it was when it was saved.")


# ---------- now, all, away ----------

def run_now(ui, name, label=""):
    """Start a backup and wait for it, for as long as somebody likes to watch."""
    unit, before = f"jpp-backup-{name}", stamp_of(name)
    if name == "snapshots" or not system.unit_exists(unit):
        unit = f"jpp-backup-now-{name}"
        ui.capture(["systemctl", "reset-failed", unit], root=True)
        code, out = ui.capture(["systemd-run", f"--unit={unit}", "--no-block", "--property=Type=oneshot", *SELF.split(), "--backup", name] + ([label] if label else []), root=True)
    else:
        code, out = ui.capture(["systemctl", "start", "--no-block", unit], root=True)
    if code != 0:
        ui.fail("The backup didn't start", out)
        return False
    start = time.time()
    while True:
        system.rest(0.5)
        st = status(name) if stamp_of(name) != before else {}       # the backup of a second ago isn't this one
        if st:
            history.add(f"Made a backup of {name}", f"{SELF} --backup {name}", root=True)
            if st["ok"]:
                ui.say(f"The {'snapshot' if name == 'snapshots' else f'backup {name}'} is ready: {st['message']}.")
            else:
                ui.fail("The backup didn't work", st["message"])
            return st["ok"]
        if system.is_active(unit) not in ("activating", "active", "reloading") and time.time() - start > 4:
            ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "cat", "-n", "15", "-u", unit, root=True)
            ui.fail("The backup stopped before it was ready", out)
            return False
        ui.say(f"Making the backup... {int(time.time() - start)} seconds. You can press Esc: it goes on by itself.")
        ui.draw()
        k = ui.getkey()
        if k == "esc":
            ui.say("The backup goes on by itself. To see if it is ready, type: show my backups")
            return False


@action("backup.now")
@guided("Back up now", "Which backup")
def now(ui, w, target=None, **said):
    path = said.get("path") or target
    if not path and "settings of" in getattr(ui, "whole", ""):
        path = "/etc/postgresql" if "postgres" in ui.whole.lower() else "/etc/mysql"
    if path:
        if there(path):
            ui.say(there(path), bad=True)
            return
        path = absolute(path)
        to = f"{TO}/once/{os.path.basename(path) or 'server'}-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
        carry_out(ui, f"Back up {path}?", [Run(f"install -d -m 700 {TO}/once"), Run(f"umask 077; tar --acls --xattrs --warning=no-file-changed --exclude={TO} -czf {q(to)} -C {q(os.path.dirname(path) or '/')} {q(os.path.basename(path) or '.')} || [ $? -eq 1 ]", undo=f"rm -f {q(to)}", timeout=None)],
                  f"{path} is saved in {to}.", [f"One file with everything in {path}. To do this every night, type: back up {path} every night"])
        return
    rows = sets()
    if not rows:
        ACTIONS["backup.new"](ui)
        return
    s = pick(ui, w, said.get("backup"))
    run_now(ui, s["name"])


@action("backup.list")
def show(ui, target=None):
    rows = sets()
    ok, out = look(ui, "find", f"{TO}/once", f"{TO}/databases", "-maxdepth", "1", "-type", "f", "-printf", "%T@ %s %p\n", root=True)
    files = sorted((ln.split(" ", 2) for ln in out.splitlines() if re.match(r"[\d.]+ \d+ /", ln)), reverse=True)
    snaps = times(ui, SNAPSHOTS)
    if not rows and not files and not snaps:
        ui.say("There are no backups yet. Type: set up a backup")
        return
    folders.listed(ui, places.Saved("Backups", saved_here, "Nothing is saved any more.", PLACE, tool=(("Back up now", lambda ui, tiles: ACTIONS["backup.now"](ui)), ("New backup", lambda ui, tiles: ACTIONS["backup.new"](ui))),
                                    says=lambda tiles: f"{', '.join(bad)} failed the last time" if (bad := [s["name"] for s in sets() if status(s["name"]) and not status(s["name"])["ok"]]) else "The backups" if rows else "Nothing is saved by itself yet"))


PLACE = ("Files and storage", "Backups and snapshots")


def saved_here(ui):
    """The boxes of all backups: those that run by themselves, the snapshots, and files made by hand."""
    found = [folders.Tile(s["name"], "folder", note=s["words"], more=last_words(s["name"]), thing=Thing("backup", s["name"], title=f"The backup {s['name']}"), group="Saved by themselves",
                          data=lambda ui, s=s: copies_view(s)) for s in sets()]
    snaps = times(ui, SNAPSHOTS)
    if snaps:
        found.append(folders.Tile("snapshots", "folder", note=system.many(len(snaps), "copy", "copies") + " of the system", more=f"the last one {time.strftime('%d %b %H:%M', time.localtime(snaps[0][1]))}", thing=Thing("snapshots", "snapshots", title="Snapshots"),
                                  group="Snapshots", data=lambda ui: copies_view(SNAPSHOTS)))
    ok, out = look(ui, "find", f"{TO}/once", f"{TO}/databases", "-maxdepth", "1", "-type", "f", "-printf", "%T@ %s %p\n", root=True)
    for t, n, p in sorted((ln.split(" ", 2) for ln in out.splitlines() if re.match(r"[\d.]+ \d+ /", ln)), reverse=True):
        found.append(folders.Tile(os.path.basename(p), "packed", int(n), float(t), p, more=os.path.dirname(p), thing=file_thing(p), group="Made by hand"))
    return found


def copies_view(s):
    """What one backup keeps now, as folders by their date. Opening one shows the files in it."""
    n = s["name"]

    def rows(ui):
        return [folders.Tile(time.strftime("%Y-%m-%d %H:%M", time.localtime(t[1])), "folder", t[2], None, t[0], more=t[3], thing=copy_thing(n, t), data=lambda ui, t=t: places.Inside(t[0], t[0], (*PLACE, n, os.path.basename(t[0])))) for t in times(ui, s)]
    tool = (("Restore", lambda ui, tiles: ACTIONS["snap.back"](ui) if n == "snapshots" else ACTIONS["backup.restore"](ui, n)),)
    if n != "snapshots":
        tool = (("Back up now", lambda ui, tiles: run_now(ui, n)), *tool, ("Test it", lambda ui, tiles: ACTIONS["backup.check"](ui, n)), ("What, when and where", lambda ui, tiles: details(ui, s)))
    return places.Saved(n, rows, "Nothing yet. Type: back up now", PLACE, tool=tool, where=f"{s['to']}/{n}", says=lambda tiles: f"{system.many(len(tiles), 'copy', 'copies')} kept, newest first")


def details(ui, s):
    t = times(ui, s)
    ui.page(f"The backup {s['name']}", table([("What", ", ".join(s["folders"] + (["all databases"] if s["databases"] else []))), ("When", s["words"]), ("Where", f"{s['to']}/{s['name']}"),
                                             ("Also on", f"{s['away']['host']}" if s.get("away") else "no other server yet"), ("Keeps", f"the last {s['keep']}"), ("Last run", last_words(s["name"]))]) +
            "\n\n## Kept now\n" + (table([(day(x[1]), system.gigabytes(x[2])) for x in t], of=[copy_thing(s["name"], x) for x in t]) or "Nothing yet."))


def where_to(w, known, given=None):
    """Ask for another server: (host, login name, port)."""
    n = w.pick("Server", [(str(i), f"{k['name']}   {k['user']}@{k['host']}") for i, k in enumerate(known)] + [("other", "Another server")],
               given="other" if not known else next((str(i) for i, k in enumerate(known) if given and given in (k["name"], k["host"])), "other" if given else None))
    if n != "other":
        return known[int(n)]["host"], known[int(n)]["user"], str(known[int(n)]["port"])
    return (w.ask("Address", "Name or address of the other server:", given=given, check=is_host), w.ask("Login name", "Login name there:", system.me(), check=is_person),
            w.ask("Port", "Port for remote login:", "22", check=is_port))


def ssh_to(port, wait=20):
    return f"ssh -p {port} -o BatchMode=yes -o ConnectTimeout={wait} -o StrictHostKeyChecking=accept-new"


def may_log_in(ui, host, user, port):
    """This server (as root) must get into the other one by itself, with a login key. Sets it up when it doesn't."""
    key, spot = "/root/.ssh/id_ed25519", f"{user}@{host}"
    try_ = f"{ssh_to(port, 10)} {q(spot)}"
    if ui.capture(["sh", "-c", f"{try_} true"], root=True, look=True)[0] != 0:
        cmd = f"[ -f {key} ] || ssh-keygen -q -t ed25519 -N '' -f {key}; ssh-copy-id -i {key}.pub -p {port} {q(spot)}"
        if not ui.sure(f"Let this server log in to {host}?", ["Backups run at night, so they need a login key instead of a password.", f"The password of {user} there is asked one last time.", "", f"This runs: {cmd}"], 1):
            return False
        ui.interactive(cmd, root=True, wait=False)
        code, out = ui.capture(["sh", "-c", f"{try_} true"], root=True, look=True)
        if code != 0:
            ui.fail(f"Logging in to {host} doesn't work yet", out)
            return False
    if ui.capture(["sh", "-c", f"{try_} 'command -v rsync'"], root=True, look=True)[0] != 0:
        ui.say(f"rsync isn't installed on {host}. Install it there first: sudo apt install rsync", bad=True)
        return False
    return True


@action("backup.away")
@guided("Copy backups to another server", "Which backup", "Server", "Folder there")
def away(ui, w, target=None, **said):
    from . import servers
    s = pick(ui, w, target)
    if s.get("away") and w.pick("It is copied already", [("change", f"To {s['away']['host']}, change that"), ("stop", "Stop copying")]) == "stop":
        carry_out(ui, "Stop copying to another server?", [Put(f"{SETS}/{s['name']}.json", json.dumps(dict(s, away=None), indent=2) + "\n")], f"{s['name']} is only saved here now.", ["The copies there stay."])
        return
    host, user, port = where_to(w, servers.load(), said.get("host"))
    folder = w.ask("Folder there", f"In which folder there? {user} must be able to write in it:", "backups", check=lambda t: None if re.fullmatch(r"[\w./-]+", t) else "Letters, numbers, / and - only.")
    if not may_log_in(ui, host, user, port):
        return
    new = dict(s, away={"host": host, "user": user, "port": int(port), "folder": folder})
    if carry_out(ui, f"Copy {s['name']} to {host} each time?", [Put(f"{SETS}/{s['name']}.json", json.dumps(new, indent=2) + "\n")], f"{s['name']} is also copied to {host} from now on.",
                 [f"After each backup, everything is copied to {folder}/{socket.gethostname()}/{s['name']} on {host}."]):
        if ui.choose("Copy it now?", ["Yes, make a backup and copy it", "No, the next time"]) == 0:
            run_now(ui, s["name"])


@action("backup.fetch")
@guided("Get backups from another server", "Server", "Folder there", "Which backup")
def fetch(ui, w, target=None, **said):
    """For a new server, after the old one is gone: its backups come here, and then Restore works as always."""
    from . import servers
    if not need(ui, "rsync", "rsync copies only what is missing, so a stopped copy goes on where it was.", "rsync"):
        return
    host, user, port = where_to(w, servers.load(), said.get("host") or target)
    folder = w.ask("Folder there", "In which folder there are they?", "backups", check=lambda t: None if re.fullmatch(r"[\w./-]+", t) else "Letters, numbers, / and - only.").rstrip("/")
    if not may_log_in(ui, host, user, port):
        return
    login = f"{ssh_to(port)} {q(f'{user}@{host}')}"
    code, out = ui.capture(["sh", "-c", f"{login} " + q(f"cd {q(folder)} && for d in */*/; do set -- \"$d\"20*/info.json; [ -f \"$1\" ] && echo \"$d $#\"; done; true")], root=True, look=True)
    if code != 0:
        ui.fail(f"I can't read {folder} on {host}", out)
        return
    found = [m.groups() for m in re.finditer(r"(?m)^([\w.-]+)/([\w.-]+)/ (\d+)$", out)]
    i = w.pick("Which backup", list(zip([f"{a}/{b}" for a, b, _ in found], lines_of([(b, f"of the server {a}", f"{n} kept") for a, b, n in found]))), empty=f"There are no backups in {folder} on {host}.")
    server, name = i.split("/")
    taken = [s["name"] for s in sets()] + ["snapshots"]
    here_ = name if name not in taken else w.ask("Name", f"There's a backup called {name} here already. Name for this one:", f"{name}-{server}"[:32], check=lambda t: is_name(t) or (f"There's already a backup called {t}." if t in taken else None))
    code, out = ui.capture(["sh", "-c", f"{login} " + q(f"cat $(ls -d {q(folder + '/' + i)}/20*/info.json | tail -n 1)")], root=True, look=True)
    try:
        info = json.loads(out[out.index("{"):])
    except ValueError:
        info = {}
    s = {"name": here_, "kind": "files", "folders": info.get("folders") or [], "databases": bool(info.get("databases")), "to": TO, "keep": 100, "words": f"it came from {server}", "calendar": "", "away": None}
    copy = f"rsync -aHAX -M--fake-super --numeric-ids -e {q(ssh_to(port))} {q(f'{user}@{host}:{folder}/{i}/')} {q(f'{TO}/{here_}/')}"
    if carry_out(ui, f"Get {name} from {host}?", [Run(f"install -d -m 700 {TO} {TO}/{here_}", undo=f"rm -rf {TO}/{here_}"), Run(copy, timeout=None), Put(f"{SETS}/{here_}.json", json.dumps(s, indent=2) + "\n", "644")],
                 f"The backup {here_} is on this server now.", ["Nothing is restored yet: you choose that next.", f"{host} keeps its copy."]):
        if ui.choose("Restore something now?", ["Yes, show me what is in it", "Not now"]) == 0:
            ACTIONS["backup.restore"](ui, here_)


# ---------- getting things back ----------

@action("backup.restore")
@guided("Restore", "Which backup", "From when", "What", "Where")
def restore(ui, w, target=None, **said):
    rows, path = sets(), said.get("path")
    given = target if target in [s["name"] for s in rows] else None
    if target and not given:
        path = path or target
    path = absolute(path) if path else None
    if path and not given:
        inside = [s for s in rows if any(f == "/" or path == f or path.startswith(f.rstrip("/") + "/") for f in s["folders"])]
        given = inside[0]["name"] if len(inside) == 1 else None
    s = pick(ui, w, given)
    when = times(ui, s)
    if path:
        ok, out = look(ui, "sh", "-c", "; ".join(f"[ -e {q(t[0] + '/files' + path)} ] && echo {q(t[0])}" for t in when) + "; true", root=True)
        when = [t for t in when if t[0] in out.splitlines()]
    folder = w.pick("From when", list(zip([t[0] for t in when], lines_of([(time.strftime("%A %d %B, %H:%M", time.localtime(t[1])), system.gigabytes(t[2]), t[3]) for t in when]))),
                    given=said.get("copy"), empty=f"{path} isn't in this backup." if path else "There's nothing saved yet. Type: back up now")
    if path:
        what = "one"
    else:
        options = [("one", "One file or folder"), ("all", f"Everything: {', '.join(s['folders'])}")] if s["folders"] else []
        what = w.pick("What", options + ([("db", "A database")] if s["databases"] else []), given="db" if not s["folders"] else None)
    if what == "db":
        from . import databases as d
        ok, out = look(ui, "find", f"{folder}/databases", "-name", "*.sql.gz", root=True)
        file = w.pick("Which database", [(f, os.path.basename(f)[:-7].split("-", 1)[1]) for f in sorted(out.split())], empty="There are no databases in this backup.")
        kind, name = os.path.basename(file)[:-7].split("-", 1)
        db = d.engine(ui, w, (kind,))
        d.put_back(ui, w, db, file, name)
        return
    if what == "one" and not path:
        text = w.ask("Which one", "Its path, or a part of its name:")
        if text.startswith("/"):
            hits = [text] if look(ui, "test", "-e", f"{folder}/files{text}", root=True)[0] else []
        else:
            ok, out = look(ui, "find", f"{folder}/files", "-iname", f"*{text}*", root=True, timeout=120)
            hits = [ln[len(folder) + 6:] for ln in out.splitlines() if ln.startswith(folder)][:500]
        path = w.pick("Found", hits, given=hits[0] if len(hits) == 1 else None, empty=f"There's nothing like {text} in this backup.")
    where = w.pick("Where", [("back", "Back in its old place"), ("else", "In another folder, to look at it first")])
    if where == "else":
        to = absolute(w.ask("Folder", "Into which folder?", os.path.expanduser(f"~/restored-{os.path.basename(folder)}")))
        src = f"{folder}/files{path}" if path else f"{folder}/files/"
        me = system.me()
        carry_out(ui, f"Put it in {to}?", [Run(f"mkdir -p {q(to)} && rsync -aHAX {q(src)} {q(to)}/ && chown -R {me}: {q(to)}", undo=None if os.path.exists(to) else f"rm -rf {q(to)}", timeout=None)], f"It is in {to} now. The files in use didn't change.")
        return
    extra = ""
    is_dir = not path or look(ui, "test", "-d", f"{folder}/files{path}", root=True)[0]
    if is_dir:
        extra = w.pick("Newer files", [("", "Keep files that were made since then"), (" --delete", "Remove them, so it is exactly as it was")])
    safe = f"{TO}/before-restore/{time.strftime('%Y%m%d-%H%M%S')}"
    plan = [Run(f"install -d -m 700 {safe}")]
    for p in [path] if path else s["folders"]:
        exists, src = look(ui, "test", "-e", p, root=True)[0], f"{folder}/files{p}"
        if not path and not look(ui, "test", "-e", src, root=True)[0]:
            continue
        if p == "/":
            ui.say("To bring back the whole server while it runs is too risky. Bring back folders one by one, like /etc or /home.", bad=True)
            return
        if look(ui, "test", "-d", src, root=True)[0]:
            plan.append(Run(f"mkdir -p {q(p)} && rsync -aHAX --relative {q(p)}/ {safe}/ && rsync -aHAX{extra} {q(src)}/ {q(p)}/" if exists else f"mkdir -p {q(p)} && rsync -aHAX {q(src)}/ {q(p)}/",
                            undo=f"rsync -aHAX --delete {q(safe + p)}/ {q(p)}/" if exists else f"rm -rf {q(p)}", timeout=None))
        else:
            plan.append(Run((f"rsync -aHAX --relative {q(p)} {safe}/ && " if exists else f"mkdir -p {q(os.path.dirname(p))} && ") + f"rsync -aHAX {q(src)} {q(p)}", undo=f"cp -a {q(safe + p)} {q(p)}" if exists else f"rm -f {q(p)}", timeout=None))
    stamp = time.strftime("%d %B, %H:%M", time.localtime(next(t[1] for t in when if t[0] == folder)))
    carry_out(ui, f"Restore {path or 'everything'}?", plan, f"{path or 'Everything'} is back as it was on {stamp}.",
              ["What is there now is saved first, so undo can bring it back.", "Programs that use these files may need a restart."], level=1 if path else 2, name=s["name"])


@action("backup.check")
@guided("Test a backup", "Which backup")
def check(ui, w, target=None, **said):
    s = SNAPSHOTS if target == "snapshots" else pick(ui, w, target)
    when = times(ui, s)
    if not when:
        ui.say("There's nothing saved yet. Type: back up now")
        return
    when = [t for t in when if t[0] == said.get("copy")] or when
    folder = when[0][0]
    ui.say("Reading the whole backup. This can take a while...")
    ok, out = look(ui, "sh", "-c", f"cd {q(folder)} && find . -type f -printf x | wc -c && find . -type f -print0 | xargs -0 -r cat >/dev/null && for f in databases/*.gz; do [ ! -e \"$f\" ] || gzip -t \"$f\" || exit 1; done", root=True, timeout=7200)
    n = re.match(r"\s*(\d+)", out)
    rows = [("Made on" if said.get("copy") else "Newest", time.strftime("%A %d %B, %H:%M", time.localtime(when[0][1]))), ("Files", n.group(1) if n else "?"), ("Size", system.gigabytes(when[0][2])), ("Can be read back", "yes, every file" if ok else "NO")]
    old = time.time() - when[0][1] > 8 * 86400 and not said.get("copy")
    if ok:
        ok2, diff = look(ui, "sh", "-c", f"rsync -aHAXn --itemize-changes {' '.join(f'--exclude={x}' for x in map(q, NEVER))} --relative {' '.join(q(f) for f in s['folders'] if os.path.exists(f))} {q(folder)}/files/ | grep -c '^>f'", root=True, timeout=3600) if s["folders"] else (True, "0")
        rows.append(("Changed since then", f"{(diff.split() or ['0'])[0]} files"))
    ui.page(f"Test of the backup {s['name']}", table(rows) + ("\n\nIt is older than a week. Type: back up now" if old else "") + ("" if ok else f"\n\n{out[-1500:]}"), status=[("The backup is good" if ok and not old else "The backup needs attention", "ok" if ok and not old else "bad")])


# ---------- snapshots ----------

@action("snap.make")
@guided("Take a snapshot", "Name")
def snap(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    updating = "updat" in words
    label = w.ask("Name", "What is it for? Like: before the update", "before the update" if updating else "", given="before the update" if updating else None, optional=True)
    if not need(ui, "rsync", "rsync copies only what changed, so snapshots are quick and small.", "rsync"):
        return
    first = not times(ui, SNAPSHOTS)
    free = shutil.disk_usage("/var").free
    if first and free < 4e9:
        ui.say(f"The first snapshot needs a few GB, and only {system.gigabytes(free)} are free. Type: make room on the disk", bad=True)
        return
    if not ui.confirm("Take a snapshot?", ["A copy of the system: programs, settings and the list of packages." + (" The first one takes a few minutes and a few GB." if first else " Only what changed takes room."),
                                           "Homes, websites and databases aren't in it, so going back never loses anybody's work. For those, set up a backup.", "", f"This runs: sudo {SELF} --backup snapshots"], 1):
        return
    if run_now(ui, "snapshots", label.replace("\n", " ")) and updating:
        ACTIONS["updates.install"](ui)


@action("snap.back")
@guided("Go back to a snapshot", "Which one")
def snap_back(ui, w, target=None, **said):
    rows = times(ui, SNAPSHOTS)
    folder = w.pick("Which one", list(zip([r[0] for r in rows], lines_of([(time.strftime("%A %d %B, %H:%M", time.localtime(r[1])), system.gigabytes(r[2]), r[3]) for r in rows]))), given=target, empty="There are no snapshots yet. Type: take a snapshot")
    r = next(x for x in rows if x[0] == folder)
    when = time.strftime("%d %B, %H:%M", time.localtime(r[1]))
    ok, out = look(ui, "sh", "-c", f"dpkg --get-selections | diff - {q(folder)}/packages.txt | head -40", root=True)
    changes = [ln.replace("<", "goes:  ").replace(">", "comes back:  ").split("\t")[0] for ln in out.splitlines() if ln[:1] in "<>"]
    if not ui.confirm("Go back to this snapshot?", [f"Programs and settings are as they were on {when} again. Homes, websites and databases stay as they are now.", "A snapshot of now is made first, so you can go forward again.", "Afterwards the server restarts."] +
                      (["", "Software that changes:"] + changes[:20] if changes else []), 2, "yes"):
        return
    if not run_now(ui, "snapshots", f"before going back to {when}"):
        return
    now_ = times(ui, SNAPSHOTS)[0][0]

    def line(source):
        return "rsync -aHAX --numeric-ids --one-file-system --delete " + " ".join(f"--exclude={q(x)}" for x in NOT_SYSTEM) + f" {q(source)}/files/ /"
    if carry_out(ui, "Go back", [Run(line(folder), undo=line(now_) + "; systemctl daemon-reload", timeout=None, show=f"rsync ... {folder}/files/ /"), Run("systemctl daemon-reload")], f"The system is as it was on {when}.", ask=False):
        ACTIONS["sys.reboot"](ui)


# ---------- the end of a backup ----------

@action("backup.remove")
@guided("Stop a backup", "Which backup")
def remove(ui, w, target=None, **said):
    s = pick(ui, w, target)
    n = s["name"]
    files = [f"{SETS}/{n}.json", f"{UNITS}/jpp-backup-{n}.timer", f"{UNITS}/jpp-backup-{n}.service"]
    old, refresh = f"{SETS}/stopped", "systemctl daemon-reload"
    carry_out(ui, f"Stop the backup {n}?", [Run(f"systemctl disable --now jpp-backup-{n}.timer", undo=f"systemctl daemon-reload; systemctl enable --now jpp-backup-{n}.timer"),
                                            Run(f"mkdir -p {old} && mv {' '.join(files)} {old}/", undo="; ".join(f"mv {old}/{os.path.basename(f)} {f}" for f in files)), Run(refresh, undo=refresh),
                                            Run(f"systemctl reset-failed jpp-backup-{n}.service", fine=True)],
              f"{n} isn't saved any more.", [f"What was saved until now stays in {s['to']}/{n}."])


@action("backup.old")
@guided("Delete old backups", "Which backup", "Older than")
def delete_old(ui, w, target=None, **said):
    places = [(s["name"], f"{s['to']}/{s['name']}") for s in sets() + [SNAPSHOTS]]
    ok, out = look(ui, "find", TO, "-maxdepth", "2", "-type", "d", "-name", "20*_*", root=True)
    for d in sorted({os.path.dirname(x) for x in out.split()}):
        if d not in [p for _, p in places]:
            places.append((os.path.basename(d), d))
    places += [("made by hand", f"{TO}/once"), ("databases, made by hand", f"{TO}/databases"), ("saved before a restore", f"{TO}/before-restore")]
    ok, out = look(ui, "du", "-sB1", *[p for _, p in places], root=True, timeout=600)
    size = {p: int(n) for n, p in (ln.split("\t") for ln in out.splitlines() if re.match(r"\d+\t", ln))}
    places = [(n, p) for n, p in places if size.get(p, 0) > 8192]
    folder = w.pick("Which backup", list(zip([p for _, p in places], lines_of([(n, system.gigabytes(size[p])) for n, p in places]))), empty="There are no old backups.")
    if said.get("n"):                       # "keep the last 7 backups"
        ok, out = look(ui, "find", folder, "-mindepth", "1", "-maxdepth", "1", "-printf", "%T@ %p\n", root=True)
        old = [ln.split(" ", 1)[1] for ln in sorted(out.splitlines(), key=lambda ln: -float(ln.split(" ", 1)[0]) if re.match(r"[\d.]+ /", ln) else 0) if re.match(r"[\d.]+ /", ln)][max(1, int(said["n"])):]
        if not old:
            ui.say(f"There are not more than {said['n']} there.")
            return
        name = os.path.basename(folder)
        carry_out(ui, f"Keep the last {said['n']}, and delete {system.many(len(old), 'older backup')}?", [Run("rm -rf -- " + " ".join(q(p) for p in old), show=f"rm -rf {folder}/...   ({len(old)} of them)", timeout=None)], f"{system.many(len(old), 'old backup')} deleted.",
                  [os.path.basename(p) for p in old[:25]] + ["This can't be undone."], level=2, name=name)
        return
    days = w.ask("Older than", "Delete what is older than how many days?", "30", check=is_number(0, 5000))
    ok, out = look(ui, "find", folder, "-mindepth", "1", "-maxdepth", "1", "-mtime", f"+{int(days) - 1}" if days != "0" else "+-1", "-printf", "%T@ %p\n", root=True)
    old = [p for _, p in sorted(ln.split(" ", 1) for ln in out.splitlines() if re.match(r"[\d.]+ /", ln))]
    ok, every = look(ui, "find", folder, "-mindepth", "1", "-maxdepth", "1", root=True)
    if len(old) == len(every.splitlines()) and old:
        old = old[:-1]                      # the newest one always stays
    if not old:
        ui.say(f"Nothing there is older than {days} days, except the newest one, which always stays.")
        return
    name = os.path.basename(folder)
    carry_out(ui, f"Delete {system.many(len(old), 'old backup')}?", [Run("rm -rf -- " + " ".join(q(p) for p in old), show=f"rm -rf {folder}/...   ({len(old)} of them)", timeout=None)], f"{system.many(len(old), 'old backup')} deleted.",
              [os.path.basename(p) for p in old[:25]] + ["The newest one always stays.", "This can't be undone."], level=2, name=name)

