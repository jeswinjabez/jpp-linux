"""Encrypted backups with restic: on this server, on another one, or in the cloud. Whoever finds them can't read them."""
import glob
import json
import os
import re
import socket
import time

from . import backup, servers, system
from .form import strong_password
from .jobs import ask_when
from .steps import Put, Run, action, carry_out, guided, is_number, lines_of, look, need, q, read, table
from .things import Thing
from .units import tell, timed, untimed

HOME = "/etc/jpp/encrypted-backups"
STATUS = "/var/lib/jpp/encrypted-backups"
CACHE = "/var/cache/jpp-restic"


def sets():
    out = []
    for f in sorted(glob.glob(f"{HOME}/*.json")):
        try:
            with open(f) as h:
                out.append(json.load(h))
        except (OSError, ValueError):
            pass
    return out


def status(name):
    try:
        with open(f"{STATUS}/{name}.json") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def tool(s):
    """The start of every restic command for this backup, for a shell of root."""
    more = f" -o sftp.command={q('ssh -p ' + str(s['ssh']['port']) + ' -o BatchMode=yes -o StrictHostKeyChecking=accept-new ' + s['ssh']['user'] + '@' + s['ssh']['host'] + ' -s sftp')}" if s.get("ssh") else ""
    return f"HOME=/root RCLONE_CONFIG=/etc/jpp/rclone.conf restic --cache-dir {CACHE} -r {q(s['repo'])} -p {HOME}/{s['name']}.pass{more}"


def place(s):
    return s.get("place") or s["repo"]


def why(out):
    for pattern, text in ((r"wrong password or no key found", "The password doesn't fit this place. Somebody else's backup is there."), (r"No space left", "The disk for the backups is full."), (r"unable to open config file|does not exist", "There is no backup at that place."),
                          (r"already locked|unable to create lock", "Another backup is still running there. Try again later. If a backup was cut off: check an encrypted backup"), (r"Permission denied|SignatureDoesNotMatch|AccessDenied", "That place doesn't let j++ in."),
                          (r"connection refused|no route|timed out|no such host", "That place doesn't answer.")):
        if re.search(pattern, out, re.I):
            return text
    return None


@action("vault.new")
@guided("Encrypted backup", "What", "Where to", "Name", "How often", "Keep", "Password")
def new(ui, w, target=None, **said):
    given = said.get("path")
    what = "own" if given else w.pick("What", [("important", "Everything important   (settings, files of people, websites, databases, apps)"), ("own", "Only some folders")])
    folders = [f for f in backup.IMPORTANT if os.path.isdir(f)] if what == "important" else \
        w.ask("Folders", "Which folders? With spaces between them:", given=given, check=lambda t: next((f"There is no folder {f}." for f in t.split() if not os.path.exists(f)), None) if t.split() else "At least one.").split()
    from . import sync
    clouds = sync.stores(ui)
    where = w.pick("Where to", [("server", "Another server"), *((f"cloud {n}", f"The cloud: {n} ({k})") for n, k in clouds), ("folder", "A folder here   (best on another disk)"), *([] if clouds else [("nocloud", "The cloud   (connect it first)")])])
    if where == "nocloud":
        ui.say("First connect the cloud storage: connect cloud storage. Then come back here.")
        return
    d = {"folders": folders, "databases": what == "important"}
    if where == "server":
        host, user, port = backup.where_to(w, servers.load(), said.get("host"))
        folder = w.ask("Folder there", f"In which folder there? {user} must be able to write in it:", "encrypted-backups", check=lambda t: None if re.fullmatch(r"[\w./-]+", t) else "Letters, numbers, / and - only.")
        d |= {"ssh": {"host": host, "user": user, "port": int(port)}}
    elif where == "folder":
        folder = w.ask("Folder", "Which folder?", "/var/backups/encrypted", check=lambda t: None if re.fullmatch(r"/[\w./-]+", t) else "It must start with /.")
    else:
        folder = w.ask("Folder there", "In which folder there? With Amazon S3 and others like it, the first part is the bucket, like my-bucket/backups:", check=lambda t: None if re.fullmatch(r"[\w./-]+", t) else "Letters, numbers, / and - only.")
    have = [s["name"] for s in sets()]
    name = w.ask("Name", "Name for the backup:", next(n for n in ("safe", *(f"safe{i}" for i in range(2, 99))) if n not in have), check=lambda t: (None if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", t) else "Small letters, digits and - only.") or (f"There is one called {t} already." if t in have else None))
    when = ask_when(w)
    keep = w.ask("Keep", "For how many days are they kept? Then one per month for a year:", "14", check=is_number(1, 3650))
    word = w.ask("Password", "The password for it. Leave it empty and j++ makes a strong one. If the place has backups already, type their password:", secret=True, optional=True, check=lambda t: None if not t or len(t) >= 8 else "At least 8, please.")
    made = not word
    word = word or strong_password(24)
    if not need(ui, "restic", "restic makes encrypted backups, and only sends what changed.", lean=True):
        return
    if where == "server" and not backup.may_log_in(ui, d["ssh"]["host"], d["ssh"]["user"], d["ssh"]["port"]):
        return
    host = socket.gethostname()
    path = f"{folder.rstrip('/')}/{host}-{name}"
    if where == "server":
        d |= {"repo": f"sftp:{d['ssh']['user']}@{d['ssh']['host']}:{path}", "place": f"{path} on {d['ssh']['host']}"}
    elif where == "folder":
        d |= {"repo": path}
    else:
        d |= {"repo": f"rclone:{where[6:]}:{path}", "place": f"{path} in {where[6:]}"}
    d |= {"name": name, "keep": int(keep), "words": when.words}
    first = [Run(f"ssh -p {d['ssh']['port']} -o BatchMode=yes {d['ssh']['user']}@{d['ssh']['host']} mkdir -p {q(folder)}")] if where == "server" else [Run(f"install -d -m 700 {q(folder)}")] if where == "folder" else []
    plan = [Run(f"install -d -m 755 {HOME} {STATUS} && install -d -m 700 {CACHE}"), Put(f"{HOME}/{name}.pass", word + "\n", "600", secret=True), Put(f"{HOME}/{name}.json", json.dumps(d, indent=1) + "\n", "644"), *first,
            Run(f"{tool(d)} cat config >/dev/null 2>&1 || {tool(d)} init", show=f"restic -r {d['repo']} init", timeout=300, explain=why), *timed(f"jpp-vault-{name}", f"The encrypted backup {name}", f"--encrypted-backup {name}", calendar=when.calendar)]
    if not carry_out(ui, f"Make the encrypted backup {name}?", plan, f"{name} runs {when.words}, to {place(d)}.", [f"Saved: {' '.join(folders)}" + (", and every database" if d["databases"] else "") + ".", "It is locked before it leaves this server. Only changes are sent, so the next ones are quick.",
                     "Without the password, nobody can bring it back. Keep it on paper or on another computer, not only on this server."], undo_what=f"{name} doesn't run any more. What was saved stays"):
        return
    if made:
        ui.page("The password", f"The password of the backup {name}:\n\n    {word}\n\nWrite it down now, and not only on this server. When this server is gone, you need three things:\n\n    the password\n    the place:  {d['repo']}\n    j++ or restic on another server\n\nTo see it again: password of an encrypted backup")
    if ui.choose("Run it now for the first time?", ["Yes, now", "No, wait"]) == 0:
        run_now(ui, d)


def pick(ui, w, given=None):
    rows = sets()
    name = w.pick("Which backup", list(zip([s["name"] for s in rows], lines_of([(s["name"], place(s), s["words"]) for s in rows]))), given=given, empty="There is no encrypted backup yet. Type: make an encrypted backup")
    return next(s for s in rows if s["name"] == name)


@action("vault.list")
def show(ui, target=None):
    rows = []
    for s in sets():
        st = status(s["name"])
        rows.append((s["name"], s["words"], time.strftime("%d %b %H:%M", time.localtime(st["time"])) if st.get("time") else "never ran", "" if not st else "fine" if st["ok"] else "FAILED", place(s)))
    ui.page("Encrypted backups", table(rows, ["Name", "", "Last", "", "Where"], of=lambda r: Thing("vault", r[0])) + "".join(f"\n\n{s['name']}: {status(s['name'])['text']}" for s in sets() if status(s["name"]) and not status(s["name"])["ok"]) if rows else "No encrypted backup yet. Type: make an encrypted backup")


def run_now(ui, s):
    carry_out(ui, "", [Run(f"systemctl start jpp-vault-{s['name']}.service", timeout=24 * 3600, explain=lambda out: status(s["name"]).get("text"))], f"{s['name']} is saved, in {place(s)}.", ask=False, undoable=False)


@action("vault.now")
@guided("Run an encrypted backup now", "Which backup")
def now(ui, w, target=None, **said):
    run_now(ui, pick(ui, w, target))


def background(args):
    """--encrypted-backup NAME: what the timer starts."""
    s = next((s for s in sets() if s["name"] == args[0]), None)
    if not s:
        raise SystemExit(f"There is no encrypted backup {args[0]}.")
    os.makedirs(STATUS, exist_ok=True)
    was, dump, text, ok = status(s["name"]), f"/var/lib/jpp/databases-{s['name']}", "", False

    def sh(line, fine=(0,)):
        code, out = system.run(["sh", "-c", line], timeout=24 * 3600)
        print(out[-3000:], flush=True)
        if code not in fine:
            raise backup.Trouble(why(out) or out.strip()[-600:] or f"restic stopped with code {code}")
        return out
    try:
        folders = [f for f in s["folders"] if os.path.exists(f)]
        if s.get("databases"):
            system.run(["sh", "-c", f"rm -f {dump}/*.sql.gz"])
            if backup.databases_to(dump):
                folders.append(dump)
        no = " ".join(f"--exclude={q(x)}" for x in backup.NEVER)
        out = sh(f"{tool(s)} backup --host {q(socket.gethostname())} {no} {' '.join(q(f) for f in folders)} 2>&1", fine=(0, 3))          # 3: some files couldn't be read
        m = re.search(r"processed (\d+) files, ([\d.]+ \w+)", out)
        sh(f"{tool(s)} forget --host {q(socket.gethostname())} --keep-within {s['keep']}d --keep-monthly 12 --prune 2>&1")
        ok, text = True, f"{m.group(1)} files, {m.group(2)}" if m else "saved"
    except (backup.Trouble, OSError) as e:
        text = str(e)
    finally:
        system.run(["sh", "-c", f"rm -f {dump}/*.sql.gz"])
    with open(f"{STATUS}/{s['name']}.json", "w") as f:
        json.dump({"time": time.time(), "ok": ok, "text": text}, f)
    if not ok:
        if was.get("ok", True):
            tell(f"The encrypted backup {s['name']} didn't work", text)
        raise SystemExit(1)


def version():
    """Which restic this is, like (0, 18)."""
    return tuple(int(n) for n in re.findall(r"\d+", system.run(["restic", "version"])[1])[:2]) or (0, 18)


def copies(ui, s):
    """[(id, when, size)], the newest first."""
    ui.say(f"Asking {place(s)}…")
    ok, out = look(ui, "sh", "-c", f"{tool(s)} snapshots --json --no-lock", root=True, timeout=120)
    try:
        rows = json.loads(out[out.index("["):out.rindex("]") + 1])
    except ValueError:
        ui.fail(f"{place(s)} didn't answer well", why(out) or out)
        return None
    return [(r["short_id"], r["time"][:16].replace("T", " "), system.gigabytes(r["summary"]["total_bytes_processed"]) if (r.get("summary") or {}).get("total_bytes_processed") else "") for r in reversed(rows)]          # restic before 0.17 doesn't tell the size


@action("vault.copies")
@guided("What an encrypted backup has", "Which backup")
def what(ui, w, target=None, **said):
    s = pick(ui, w, target)
    rows = copies(ui, s)
    if rows is not None:
        ui.page(f"{s['name']}: what is saved", table([(when, size, ident) for ident, when, size in rows], ["When", "Size", ""]) + "\n\nTo bring something back, type: bring back files from an encrypted backup" if rows else "Nothing is saved yet. Type: run an encrypted backup now")


@action("vault.back")
@guided("Bring files back from an encrypted backup", "Which backup", "From when", "What", "Where to")
def back(ui, w, target=None, **said):
    s = pick(ui, w, target)
    rows = copies(ui, s)
    if rows is None:
        return
    ident = w.pick("From when", [(i, f"{when}   {size}".rstrip()) for i, when, size in rows], empty="Nothing is saved yet.")

    kinds = {}

    def in_it(t):
        if not t.startswith("/"):
            return "The whole path please, like /home/anita/letter.txt"
        t = t.rstrip("/")
        ok, out = look(ui, "sh", "-c", f"{tool(s)} ls --json --no-lock {ident} {q(t)}", root=True, timeout=120)
        m = next((m for m in re.finditer(r'(?m)^\{.*"type":"(\w+)".*"path":"((?:[^"\\]|\\.)*)".*$', out) if json.loads(f'"{m.group(2)}"') == t), None)
        kinds[t] = m.group(1) if m else ""
        return None if ok and m else f"{t} isn't in this backup. Saved are: {' '.join(s['folders'])}"
    path = w.ask("What", "Which file or folder? The whole path, like /home/anita/letter.txt:", given=said.get("path"), check=in_it).rstrip("/")
    how = w.pick("Where to", [("aside", "Next to it, in a folder of its own   (nothing is replaced)"), ("over", "Back in its place   (what is there now is replaced)")])
    if how == "aside":
        to = f"/var/restored/{s['name']}-{time.strftime('%Y%m%d-%H%M%S')}"
        plan = [Run(f"install -d -m 700 /var/restored {to}"), Run(f"{tool(s)} restore {ident} --target {to} --include {q(path)} 2>&1", timeout=24 * 3600, show=f"restic restore {ident} --target {to} --include {path}", explain=why)]
        carry_out(ui, f"Bring {path} back?", plan, f"It is in {to}{path}. Only an admin can open that folder.")
        return
    exact = f"mkdir -p {q(path)} && {tool(s)} restore {q(ident + ':' + path)} --target {q(path)} --delete 2>&1", f"restic restore {ident}:{path} --target {path} --delete"       # only ever inside that folder
    if kinds.get(path) == "dir" and version() < (0, 17):        # it can't leave away what came later, so that is done here
        if not need(ui, "rsync", "rsync copies folders, and leaves away what wasn't there before."):
            return
        exact = (f"t=$(mktemp -d /var/restored/.back.XXXXXX) && trap 'rm -rf \"$t\"' EXIT && {tool(s)} restore {ident} --target \"$t\" --include {q(path)} 2>&1 && mkdir -p {q(path)} && rsync -aHAX --delete \"$t\"{q(path)}/ {q(path)}/",
                 f"restic restore {ident} --include {path}, then rsync --delete to {path}")
    keep, there = f"{path}.before-{time.strftime('%Y%m%d-%H%M%S')}", look(ui, "test", "-e", path, root=True)[0]
    plan = [Run("install -d -m 700 /var/restored"), Run(f"cp -a {q(path)} {q(keep)}", undo=f"if [ -e {q(keep)} ]; then rm -rf {q(path)}; mv {q(keep)} {q(path)}; fi", timeout=7200) if there else Run(f"[ ! -e {q(path)} ]", undo=f"rm -rf {q(path)}", show=f"look that there is no {path}"),
            Run(exact[0], timeout=24 * 3600, show=exact[1], explain=why) if kinds.get(path) == "dir" else
            Run(f"{tool(s)} restore {ident} --target / --include {q(path)} 2>&1", timeout=24 * 3600, show=f"restic restore {ident} --target / --include {path}", explain=why)]
    carry_out(ui, f"Put {path} back as it was?", plan, f"{path} is as it was.", [f"What is there now is kept as {keep}." if there else "It isn't there now."])


@action("vault.check")
@guided("Check an encrypted backup", "Which backup", "How")
def check(ui, w, target=None, **said):
    s = pick(ui, w, target)
    how = w.pick("How", [("quick", "Quick: is everything there?"), ("some", "Read a tenth of it"), ("all", "Read all of it   (slow, and it is all downloaded)")])
    ui.say("Checking…")
    look(ui, "sh", "-c", f"{tool(s)} unlock", root=True, timeout=120)                       # only takes locks away whose program is gone
    ok, out = look(ui, "sh", "-c", f"{tool(s)} check {'' if how == 'quick' else '--read-data-subset=10%' if how == 'some' else '--read-data'} 2>&1", root=True, timeout=24 * 3600)
    if ok and "no errors were found" in out:
        ui.say(f"{s['name']} is fine. No errors.")
    else:
        ui.fail(f"{s['name']} has a problem", why(out) or out)


@action("vault.password")
@guided("Password of an encrypted backup", "Which backup")
def password(ui, w, target=None, **said):
    s = pick(ui, w, target)
    ui.page(f"The password of {s['name']}", f"    {(read(ui, HOME + '/' + s['name'] + '.pass') or '?').strip()}\n\nThe place:\n\n    {s['repo']}\n\nKeep both on paper or on another computer. On a new server, this shows what is saved:\n\n    restic -r {s['repo']} snapshots")


@action("vault.connect")
@guided("Use the encrypted backup of an old server", "Where", "Password", "Name")
def connect(ui, w, target=None, **said):
    """After the old server is gone: its backup shows up here, only to bring things back."""
    repo = w.ask("Where", "The place as it was shown with the password, like sftp:root@10.0.0.5:/backups/web1-safe or a folder:", check=lambda t: None if re.fullmatch(r"(sftp:[\w.-]+@[\w.-]+:\S+|rclone:\w+:\S+|/\S+)", t) else "Like sftp:NAME@SERVER:/folder, rclone:CLOUD:folder, or /folder.")
    word = w.ask("Password", "The password of the backup:", secret=True)
    have = [s["name"] for s in sets()]
    name = w.ask("Name", "Name for it here:", "old", check=lambda t: (None if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", t) else "Small letters, digits and - only.") or (f"There is one called {t} already." if t in have else None))
    if not need(ui, "restic", "restic reads encrypted backups.", lean=True):
        return
    d = {"name": name, "folders": ["everything that the old server saved"], "databases": False, "repo": repo, "keep": 3650, "words": "only to bring things back", "old": True}
    m = re.match(r"sftp:([\w.-]+)@([\w.-]+):", repo)
    if m:
        d["ssh"] = {"user": m.group(1), "host": m.group(2), "port": 22}
        if not backup.may_log_in(ui, m.group(2), m.group(1), 22):
            return
    plan = [Run(f"install -d -m 755 {HOME} {STATUS} && install -d -m 700 {CACHE}"), Put(f"{HOME}/{name}.pass", word + "\n", "600", secret=True), Run(f"{tool(d)} cat config >/dev/null", show=f"restic -r {repo} cat config", timeout=120, explain=why), Put(f"{HOME}/{name}.json", json.dumps(d, indent=1) + "\n", "644")]
    carry_out(ui, "Connect to that backup?", plan, "It is connected. Next: bring back files from an encrypted backup", ["Nothing is written there. This is only for bringing things back."])


@action("vault.remove")
@guided("Stop an encrypted backup", "Which backup", "What is saved")
def remove(ui, w, target=None, **said):
    s = pick(ui, w, target)
    gone = False if s.get("old") or not s["repo"].startswith("/") else w.pick("What is saved", [(False, "Keep it"), (True, "Delete it for good")])
    plan = ([] if s.get("old") else untimed(f"jpp-vault-{s['name']}")) + [Run(f"install -d -m 700 {HOME}/stopped && mv {HOME}/{s['name']}.json {HOME}/{s['name']}.pass {HOME}/stopped/", undo=f"mv {HOME}/stopped/{s['name']}.json {HOME}/stopped/{s['name']}.pass {HOME}/")]
    if gone:
        plan.append(Run(f"rm -rf --one-file-system {q(s['repo'])}"))
    carry_out(ui, f"Stop the encrypted backup {s['name']}?", plan, f"{s['name']} doesn't run any more.", [f"Everything in {s['repo']} is deleted for good."] if gone else [f"What is saved in {place(s)} stays. Its password is kept in {HOME}/stopped."], level=2 if gone else 1, name=s["name"], undoable=not gone)
