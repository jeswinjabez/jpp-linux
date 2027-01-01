"""Folders that stay the same, on this server, on another one or in the cloud; and storage in the cloud, with rclone."""
import glob
import json
import os
import re

from . import servers, system
from .jobs import ask_when
from .steps import Put, Run, absolute, action, carry_out, guided, is_name, is_url, lines_of, look, need, q, read, table, there
from .things import Thing

SYNCS, CLOUDS = "/etc/jpp/sync", "/etc/jpp/rclone.conf"
CLOUD = f"rclone --config {CLOUDS}"


# ---------- folders that stay the same ----------

SCRIPT = """#!/bin/sh
# Written by j++: {title}
[ -d {src} ] || {{ echo "{plain} isn't there"; exit 1; }}
# an empty folder is most often a disk that is missing. Then nothing is deleted on the other side.
[ -n "$(ls -A {src})" ] || {{ echo "{plain} is empty, so I did nothing"; exit 1; }}
{line}
"""
OLD = ".jpp-old"            # what was changed or deleted in the second folder, for 30 days


def syncs():
    out = []
    for f in sorted(glob.glob(f"{SYNCS}/*.json")):
        try:
            with open(f) as h:
                out.append({**json.load(h), "name": os.path.basename(f)[:-5]})
        except (OSError, ValueError):
            pass
    return out


def where(d):
    return f"{d['cloud']}:{d['to']}" if d.get("cloud") else f"{d['server']}:{d['to']}" if d.get("server") else d["to"]


@action("sync.new")
@guided("Keep two folders the same", "Folder", "Where is the second one", "Which way", "How often", "Name")
def new(ui, w, target=None, **said):
    src = absolute(w.path("Folder", "Which folder?", "folder", given=said.get("path") or target, check=there))
    clouds = stores(ui)
    typed = getattr(ui, "typed", "").lower()
    kind = w.pick("Where is the second one", [("here", "On this server, like on another disk"), ("server", "On another server"), ("cloud", "In the cloud")], given="cloud" if "cloud" in typed else "here" if said.get("to") else "server" if said.get("server") or "server" in typed else None)
    server = cloud = ""
    if kind == "server":
        s = servers.pick(ui, w, said.get("server"), name="Server", one=True)
        server = s["name"]
        to = w.ask("Folder there", "Which folder there? It is made when it isn't there.", src, check=lambda t: None if t.startswith("/") and t != "/" else "A whole path, like /srv/copy")
    elif kind == "cloud":
        if not clouds:
            ui.say("No cloud storage is connected yet. Type: connect cloud storage", bad=True)
            return
        cloud = w.pick("Which storage", [(c, f"{c}   {k}") for c, k in clouds])
        to = w.ask("Folder there", "Which folder there? With S3, the first part is the bucket.", os.path.basename(src))
    else:
        to = absolute(w.ask("Second folder", "The second folder. It is made when it isn't there.", given=said.get("to"), check=lambda t: None if t.startswith("/") and t != "/" else "A whole path, like /mnt/disk2/copy"))
        if (to + "/").startswith(src + "/") or (src + "/").startswith(to + "/"):
            ui.say("One of the two is inside the other. That can't work.", bad=True)
            return
    way = w.pick("Which way", [("mirror", "The second follows the first: what is new, changed or deleted there, is so here too"), ("add", "Only add and change. Nothing is ever deleted in the second")] + ([("both", "Both ways: a change in one goes to the other")] if kind != "cloud" else []))
    when = ask_when(w)
    guess = re.sub(r"[^a-z0-9_-]", "-", os.path.basename(src).lower()) or "files"
    taken = [d["name"] for d in syncs()]
    name = w.ask("Name", "A name for it:", guess if guess not in taken else None, check=lambda t: is_name(t) or (f"There is already one called {t}." if t in taken else None))
    program = "rclone" if cloud else "unison" if way == "both" else "rsync"
    if not need(ui, program, f"{program} compares the two and copies only what changed.", program, lean=True):
        return
    d = {"from": src, "to": to, "server": server, "cloud": cloud, "way": way, "words": when.words, "calendar": when.calendar}
    first = []
    if server:
        code, out = servers.on(s, f"command -v {program} && mkdir -p {q(to)} && ls -A {q(to)} | head -3 | wc -l", True, 40)
        if code and not servers.reason(s, code, out):
            first = [Run(servers.far(s, f"export DEBIAN_FRONTEND=noninteractive; apt-get update -q; apt-get -o DPkg::Lock::Timeout=600 install -y {program} && mkdir -p {q(to)}"), show=f"(on {server}) apt-get install {program}", timeout=600)]
        elif code:
            ui.say(f"{server}: {servers.reason(s, code, out)}", bad=True)
            return
        full = not first and out.split()[-1:] != ["0"]
    else:
        full = not cloud and os.path.isdir(to) and any(n != OLD for n in os.listdir(to))
    line = command(ui, d, s if server else None)
    lines = [f"{when.words[0].upper()}{when.words[1:]}: {src} to {where(d)}." if way != "both" else f"{when.words[0].upper()}{when.words[1:]}: {src} and {where(d)} become the same."]
    if way == "mirror":
        lines.append(f"What is changed or deleted there is kept for 30 days in {to}/{OLD}." if not cloud else "What is deleted here is deleted there too.")
    if way == "both":
        lines.append("When a file was changed in both, the newer one stays.")
    if full and way == "mirror":
        lines.append(f"{where(d)} has files already. Those that aren't in {src} go to {OLD}." if not cloud else "")
    unit = f"jpp-sync-{name}"
    service = f"# Made with j++.\n[Unit]\nDescription=Keep {src} and {where(d)} the same (j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\nEnvironment=HOME=/root\nExecStart=/bin/sh {SYNCS}/{name}.sh\n"
    timer = f"# Made with j++.\n[Unit]\nDescription=Keep {src} and its second folder the same (j++)\n\n[Timer]\nOnCalendar={when.calendar}\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n"
    script = SCRIPT.format(title=f"{src} to {where(d)}", src=q(src), plain=src.replace('"', ""), line=line)
    if way == "both" and server:            # unison takes only the name of a program there
        first.append(Put(f"{SYNCS}/ssh-{server}", f'#!/bin/sh\nexec {ssh_to(s)} "$@"\n', "755"))
    plan = [*first, Put(f"{SYNCS}/{name}.json", json.dumps(d, indent=1) + "\n", "644"), Put(f"{SYNCS}/{name}.sh", script, "755"), Put(f"/etc/systemd/system/{unit}.service", service, "644"), Put(f"/etc/systemd/system/{unit}.timer", timer, "644"),
            Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(f"systemctl enable -q --now {unit}.timer", undo=f"systemctl disable -q --now {unit}.timer")]
    if carry_out(ui, f"Keep {src} and {where(d)} the same?", plan, f"{name} runs {when.words}.", [x for x in lines if x]) and ui.choose("Do it now for the first time?", ["Yes, now", "No, wait"]) == 0:
        run_now(ui, name)


def ssh_to(server):
    """The start of an ssh command to this server, also when root runs it."""
    import shlex
    me = system.me()
    return shlex.join(([] if me == "root" else ["runuser", "-u", me, "--"]) + servers.ssh(server)[:-1])


def command(ui, d, server):
    src, to = d["from"].rstrip("/"), d["to"].rstrip("/")
    if d["cloud"]:
        return f"exec {CLOUD} {'sync' if d['way'] == 'mirror' else 'copy'} --stats-one-line --stats 0 -v {q(src)} {q(d['cloud'] + ':' + to)} 2>&1"
    shell = ""
    if server:
        shell = ssh_to(server)
        host = servers.ssh(server)[-1]
        admin = "" if server["user"] == "root" else "sudo -n "
    if d["way"] == "both":
        far = f"ssh://{host}/{to}" if server else to
        return (f"mkdir -p {q(to) if not server else q(src)}\n"
                f"exec unison {q(src)} {q(far)} -batch -auto -prefer newer -times -owner -group -numericids -confirmbigdel=false -logfile /dev/null -ui text" + (f" -sshcmd {q(SYNCS + '/ssh-' + server['name'])} -servercmd {q(admin + 'unison')}" if server else ""))
    old = f" --backup --backup-dir={q(to + '/' + OLD)}/$(date +%Y%m%d) --delete --exclude=/{OLD}" if d["way"] == "mirror" else ""
    clean = f"find {q(to + '/' + OLD)} -mindepth 1 -maxdepth 1 -type d -mtime +30 -exec rm -rf {{}} + 2>/dev/null; true"
    if server:
        base = f"rsync -aHAX --numeric-ids --stats{old} -e {q(shell)} --rsync-path={q(admin + 'rsync')} {q(src)}/ {q(host + ':' + to + '/')}"
        return base
    return f"mkdir -p {q(to)}\nrsync -aHAX --stats{old} {q(src)}/ {q(to)}/ || exit 1\n" + (clean if d["way"] == "mirror" else "")


def run_now(ui, name, title="", lines=()):
    carry_out(ui, title, [Run(f"systemctl start jpp-sync-{name}.service", timeout=36000, explain=lambda out: last_words(ui, name))], f"{name} is done. Both are the same now.", list(lines), ask=bool(title), undoable=False)


def last_words(ui, name):
    ok, out = look(ui, "journalctl", "-u", f"jpp-sync-{name}.service", "-n", "8", "-o", "cat", "--no-pager", root=True)
    rows = [ln for ln in out.splitlines() if ln.strip() and not re.search(r"systemd|^(Starting|Finished|Failed)|Main process|Consumed|Failed with result", ln)]
    return rows[-1][:200] if rows else None


def pick(ui, w, given):
    rows = syncs()
    name = w.pick("Which one", list(zip([d["name"] for d in rows], lines_of([(d["name"], d["from"], where(d), d["words"]) for d in rows]))), given=given, empty="No folders are kept the same yet. Type: keep two folders the same")
    return next(d for d in rows if d["name"] == name)


@action("sync.list")
def show(ui, target=None):
    rows = []
    for d in syncs():
        code, out = system.run(["systemctl", "show", f"jpp-sync-{d['name']}.service", "-p", "Result,ExecMainExitTimestamp,ActiveState"])
        p = dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)
        when = " ".join(p.get("ExecMainExitTimestamp", "").split()[1:3])
        state = "running now" if p.get("ActiveState") == "activating" else "not yet" if not when else "FAILED: " + (last_words(ui, d["name"]) or "?")[:80] if p.get("Result") != "success" else f"done {when}"
        rows.append((d["name"], d["from"], {"mirror": "->", "add": "+>", "both": "<->"}[d["way"]], where(d), d["words"], state))
    ui.page("Folders that stay the same", table(rows, ["Name", "First", "", "Second", "When", "Last time"], of=[Thing("sync", r[0], folder=r[1]) for r in rows]) or "None yet. Type: keep two folders the same")


@action("sync.now")
@guided("Make them the same now", "Which one")
def now(ui, w, target=None, **said):
    d = pick(ui, w, said.get("name") or target)
    run_now(ui, d["name"], f"Make {d['name']} the same now?", [f"{d['from']}  {'and' if d['way'] == 'both' else 'to'}  {where(d)}", {
        "mirror": "What is no longer in the first is taken out of the second too.", "add": "Nothing is deleted.", "both": "When a file was changed in both, the newer one stays."}[d["way"]]])


@action("sync.remove")
@guided("Stop keeping folders the same", "Which one")
def remove(ui, w, target=None, **said):
    d = pick(ui, w, said.get("name") or target)
    unit = f"jpp-sync-{d['name']}"
    keep = "/var/lib/jpp/sync"
    plan = [Run(f"systemctl disable -q --now {unit}.timer", undo=f"systemctl enable -q --now {unit}.timer"), Run(f"mkdir -p {keep}")]
    for f in (f"/etc/systemd/system/{unit}.service", f"/etc/systemd/system/{unit}.timer", f"{SYNCS}/{d['name']}.sh", f"{SYNCS}/{d['name']}.json"):
        plan.append(Run(f"mv {f} {keep}/", undo=f"mv {keep}/{os.path.basename(f)} {f}"))
    carry_out(ui, f"Stop {d['name']}?", plan + [Run("systemctl daemon-reload", undo="systemctl daemon-reload")], f"{d['name']} doesn't run any more. Both folders stay as they are.")


# ---------- storage in the cloud ----------

S3 = {"amazon": ("Amazon S3", "AWS", ""), "backblaze": ("Backblaze B2", "Other", "s3.REGION.backblazeb2.com"), "cloudflare": ("Cloudflare R2", "Cloudflare", "ACCOUNT.r2.cloudflarestorage.com"), "wasabi": ("Wasabi", "Wasabi", "s3.wasabisys.com"),
      "hetzner": ("Hetzner Object Storage", "Other", "fsn1.your-objectstorage.com"), "other": ("Another one that speaks S3, like MinIO", "Other", "s3.example.com")}
BROWSER = {"drive": "Google Drive", "dropbox": "Dropbox", "onedrive": "Microsoft OneDrive"}


def stores(ui):
    """[(name, what it is)]"""
    text = read(ui, CLOUDS) or ""
    out = []
    for name, body in re.findall(r"(?ms)^\[([^\]]+)\]\n(.*?)(?=^\[|\Z)", text):
        c = dict(re.findall(r"(?m)^(\w+) = (.*)$", body))
        out.append((name, c.get("jpp") or c.get("type", "?")))
    return out


@action("cloud.add")
@guided("Connect cloud storage", "Which one", "Name", "Login")
def cloud_add(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    kinds = [(k, v[0]) for k, v in S3.items() if k != "other"] + list(BROWSER.items()) + [("webdav", "Nextcloud, or another one with WebDAV"), ("other", S3["other"][0])]
    guess = next((k for k, words in (("amazon", "amazon|aws"), ("backblaze", "backblaze|b2"), ("cloudflare", "cloudflare|r2"), ("wasabi", "wasabi"), ("hetzner", "hetzner"), ("drive", "google"), ("dropbox", "dropbox"), ("onedrive", "onedrive|one drive"), ("webdav", "nextcloud|webdav|owncloud")) if re.search(words, typed)), None)
    kind = w.pick("Which one", kinds, given=guess)
    have = [n for n, _ in stores(ui)]
    name = w.ask("Name", "A short name for it:", next(n for n in [kind, *(f"{kind}{i}" for i in range(2, 99))] if n not in have), check=lambda t: is_name(t) or (f"There is already one called {t}." if t in have else None))
    label = dict(kinds)[kind].split(",")[0]
    if kind in S3:
        _, provider, point = S3[kind]
        end = w.ask("Address", "The address of the storage (endpoint):", point if "REGION" not in point and "ACCOUNT" not in point and kind != "other" else None, check=lambda t: None if re.fullmatch(r"(https?://)?[\w.-]+(:\d+)?/?", t) else f"Like {point}") if point else ""
        region = w.ask("Region", "In which region? Like eu-central-1", "us-east-1") if kind == "amazon" else ""
        key = w.ask("Access key", "The access key (key ID):")
        secret = w.ask("Secret key", "The secret key:", secret=True)
        body = {"type": "s3", "provider": provider, "access_key_id": key, "secret_access_key": secret, **({"endpoint": end} if end else {}), **({"region": region} if region else {})}
        lines = []
    elif kind == "webdav":
        url = w.ask("Address", "Its address. For Nextcloud: https://cloud.example.com/remote.php/dav/files/NAME", check=is_url)
        user = w.ask("Login name", "Login name there:")
        secret = w.ask("Password", "Password. For Nextcloud better an app password: Settings, Security.", secret=True)
        body, lines = {"type": "webdav", "url": url, "vendor": "nextcloud" if "remote.php" in url else "other", "user": user}, []
    else:
        token = w.ask("Login", f"{label} needs a browser. On your own computer, install rclone (rclone.org/downloads) and run there: rclone authorize \"{kind}\"   Then paste here what it shows between the arrows:", secret=True, check=lambda t: None if t.strip().startswith("{") and "access_token" in t else "It starts with { and has access_token in it.")
        body = {"type": kind, "token": token.strip(), **({"scope": "drive"} if kind == "drive" else {})}
        lines = ["The login can be taken back in your account there at any time."]
    if not need(ui, "rclone", "rclone talks to cloud storage of every kind.", "rclone", lean=True):
        return
    if kind == "webdav":
        ok, hidden = look(ui, "rclone", "obscure", "-", data=secret)
        body["pass"] = hidden.strip()
    text = read(ui, CLOUDS) or "# Written by j++: storage in the cloud\n"
    new = text.rstrip("\n") + f"\n\n[{name}]\njpp = {label}\n" + "".join(f"{k} = {v}\n" for k, v in body.items())
    plan = [Put(CLOUDS, new, "600", secret=True), Run(f"{CLOUD} lsd {name}: --contimeout 15s --timeout 40s --retries 1 --low-level-retries 1 >/dev/null", show=f"rclone lsd {name}:   (does the login work?)", timeout=100, explain=why)]
    carry_out(ui, f"Connect {label}?", plan, f"{label} is connected as {name}. Next: sync a folder to the cloud", [*lines, f"The login is kept in {CLOUDS}. Only root can read it."])


def why(out):
    for pattern, text in ((r"SignatureDoesNotMatch|InvalidAccessKeyId|Unauthorized|401|403|invalid_grant|AccessDenied", "The storage doesn't accept that login."), (r"no such host|lookup ", "There is no storage at that address."),
                          (r"timeout|refused|unreachable", "The storage doesn't answer."), (r"certificate", "The certificate at that address isn't valid.")):
        if re.search(pattern, out, re.I):
            return text
    return None


def pick_store(ui, w, given=None):
    rows = stores(ui)
    return w.pick("Which storage", [(n, f"{n}   {k}") for n, k in rows], given=given, empty="No cloud storage is connected yet. Type: connect cloud storage")


@action("cloud.list")
def cloud_list(ui, target=None):
    rows = []
    for n, k in stores(ui):
        ok, out = look(ui, "sh", "-c", f"{CLOUD} about {q(n)}: --json --contimeout 10s --retries 1", root=True, timeout=40)
        try:
            a = json.loads(out) if ok else {}
        except ValueError:
            a = {}
        if not ok:
            ok, out = look(ui, "sh", "-c", f"{CLOUD} lsd {q(n)}: --contimeout 10s --retries 1", root=True, timeout=40)
        rows.append((n, k, "works" if ok else "DOESN'T WORK: " + (why(out) or "?"), f"{system.gigabytes(a['used'])} used" if a.get("used") is not None else "", f"{system.gigabytes(a['free'])} free" if a.get("free") is not None else ""))
    ui.page("Storage in the cloud", table(rows, ["Name", "", "", "", ""], of=[Thing("cloud", r[0]) for r in rows]) or "None is connected yet. Type: connect cloud storage")


@action("cloud.files")
@guided("What is in the cloud storage", "Which storage", "Folder")
def files(ui, w, target=None, **said):
    n = pick_store(ui, w, said.get("name") or target)
    folder = w.ask("Folder", "Which folder there? Nothing: the top.", optional=True)
    ui.say(f"Asking {n}...")
    ok, out = look(ui, "sh", "-c", f"{CLOUD} lsjson {q(n + ':' + folder)} --contimeout 15s --retries 1", root=True, timeout=90)
    ui.say("")
    if not ok:
        ui.fail(f"{n} doesn't show it", out)
        return
    rows = sorted(json.loads(out), key=lambda r: (not r["IsDir"], r["Name"].lower()))
    ui.page(f"{n}: {folder or 'the top'}", table([(r["Name"] + ("/" if r["IsDir"] else ""), "" if r["IsDir"] else system.gigabytes(r["Size"]), r["ModTime"][:16].replace("T", " ") if not r["IsDir"] else "") for r in rows], ["Name", "Size", "Changed"]) or "Nothing is there.")


@action("cloud.send")
@guided("Copy to the cloud once", "What", "Which storage", "Folder there")
def send(ui, w, target=None, **said):
    path = absolute(w.path("What", "Which file or folder?", "any", given=said.get("path") or target, check=there))
    n = pick_store(ui, w)
    to = w.ask("Folder there", "Into which folder there? With S3, the first part is the bucket.", "copies")
    goal = f"{n}:{to.strip('/')}" + (f"/{os.path.basename(path)}" if os.path.isdir(path) else "")
    carry_out(ui, f"Copy {os.path.basename(path)} to {n}?", [Run(f"{CLOUD} copy {q(path)} {q(goal)} --stats-one-line --stats 0", show=f"rclone copy {path} {goal}", timeout=36000, explain=why)], f"{os.path.basename(path)} is in {goal}.", undoable=False)


@action("cloud.get")
@guided("Bring something back from the cloud", "Which storage", "What", "Where to")
def get(ui, w, target=None, **said):
    n = pick_store(ui, w, said.get("name") or target)
    what = w.ask("What", "Which file or folder there? Like copies/photos", check=lambda t: None if t.strip("/") else "A name, please.").strip("/")
    to = absolute(w.ask("Where to", "Into which folder here?", "/srv/from-cloud", check=lambda t: None if t.startswith("/") and t != "/" else "A whole path, like /srv/from-cloud"))
    ok, out = look(ui, "sh", "-c", f"{CLOUD} lsjson --stat {q(n + ':' + what)} --contimeout 15s --retries 1", root=True, timeout=60)
    if not ok:
        ui.say(why(out) or f"{n} has nothing called {what}.", bad=True)
        return
    folder = '"IsDir":true' in out.replace(" ", "")
    if folder and look(ui, "sh", "-c", f"{CLOUD} lsf --max-depth 1 {q(n + ':' + what)} --contimeout 15s --retries 1 | head -1", root=True, timeout=60)[1].strip() == "":
        ui.say(f"{n} has nothing in {what}.", bad=True)           # S3 says yes to every folder, also when there is none
        return
    goal = f"{to}/{os.path.basename(what)}" if folder else to
    taken = os.path.exists(f"{to}/{os.path.basename(what)}")
    carry_out(ui, f"Bring {what} back?", [Run(f"mkdir -p {q(goal)} && {CLOUD} copy {q(n + ':' + what)} {q(goal)}", undo=None if taken else f"rm -rf {q(to + '/' + os.path.basename(what))}", show=f"rclone copy {n}:{what} {goal}", timeout=36000, explain=why)], f"{what} is in {to} now.",
              ["Files there with the same name are replaced."] if taken else [])


@action("cloud.mount")
@guided("Show cloud storage as a folder", "Which storage", "Folder here")
def mount(ui, w, target=None, **said):
    n = pick_store(ui, w, said.get("name") or target)
    unit = f"jpp-cloud-{n}"
    if os.path.exists(f"/etc/systemd/system/{unit}.service"):
        carry_out(ui, f"Stop showing {n} as a folder?", [Run(f"systemctl disable -q --now {unit}", undo=f"systemctl enable -q --now {unit}"), Run(f"mv /etc/systemd/system/{unit}.service /var/lib/{unit}.off && systemctl daemon-reload", undo=f"mv /var/lib/{unit}.off /etc/systemd/system/{unit}.service && systemctl daemon-reload")], f"{n} is no folder here any more. Its files stay in the cloud.")
        return
    to = absolute(w.ask("Folder here", "As which folder?", f"/mnt/{n}", check=lambda t: "A whole path, like /mnt/cloud" if not t.startswith("/") or t == "/" else "That folder has files in it." if os.path.isdir(t) and os.listdir(t) else None))
    sub = w.ask("Folder there", "Only one folder of it? Nothing: all. With S3, the bucket.", optional=True)
    if not need(ui, "fuse3", "fuse shows a program like a disk.", "fusermount3", lean=True):
        return
    text = f"[Unit]\nDescription=Cloud storage {n} at {to} (j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=notify\nExecStart=/usr/bin/{CLOUD} mount {n}:{sub} {to} --allow-other --vfs-cache-mode writes --cache-dir /var/cache/rclone\nExecStop=/bin/fusermount3 -uz {to}\nRestart=on-failure\nRestartSec=20\n\n[Install]\nWantedBy=multi-user.target\n"
    carry_out(ui, f"Show {n} at {to}?", [Run(f"mkdir -p {q(to)}"), Put(f"/etc/systemd/system/{unit}.service", text, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(f"systemctl enable -q --now {unit}", undo=f"systemctl disable -q --now {unit}", timeout=90)], f"The files of {n} are in {to} now.",
              ["It is as slow as your internet. For work, better keep a folder the same."])


@action("cloud.remove")
@guided("Disconnect cloud storage", "Which storage")
def cloud_remove(ui, w, target=None, **said):
    n = pick_store(ui, w, said.get("name") or target)
    used = [d["name"] for d in syncs() if d.get("cloud") == n] + (["the folder that shows it"] if os.path.exists(f"/etc/systemd/system/jpp-cloud-{n}.service") else [])
    if used:
        ui.say(f"{n} is still used by {' and '.join(used)}. Stop that first.", bad=True)
        return
    text = read(ui, CLOUDS) or ""
    new = re.sub(rf"(?ms)^\[{re.escape(n)}\]\n.*?(?=^\[|\Z)", "", text)
    carry_out(ui, f"Disconnect {n}?", [Put(CLOUDS, new.rstrip("\n") + "\n", "600", secret=True)], f"{n} is disconnected. Its files stay in the cloud.")
