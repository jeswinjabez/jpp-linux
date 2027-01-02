"""Viruses and rootkits, and an alarm when important files change."""
import hashlib
import json
import os
import re
import time

from . import system
from .steps import Put, Run, action, carry_out, guided, look, need, q, read, table
from .things import Thing
from .units import Quiet, tell, timed, untimed

AWAY = "/var/lib/jpp/quarantine"
SIGNS = "/var/lib/clamav"
SKIP = "--exclude-dir=^/proc --exclude-dir=^/sys --exclude-dir=^/dev --exclude-dir=^/run --exclude-dir=^/var/lib/jpp/quarantine --exclude-dir=^/var/lib/docker --exclude-dir=^/var/lib/clamav"


def scanner(ui):
    """ClamAV, with its list of known viruses. False when it can't work."""
    if not need(ui, "clamav clamav-freshclam", "ClamAV looks for viruses. Its list of known ones is renewed by itself.", "clamscan", lean=True):
        return False
    if not known():
        ui.say("Getting the list of known viruses. That takes a few minutes…")
        for _ in range(90):
            if known():
                break
            system.rest(2)
        else:
            look(ui, "sh", "-c", "systemctl stop clamav-freshclam; freshclam; systemctl start clamav-freshclam", root=True, timeout=900)
    if not known():
        ui.say("The list of known viruses isn't there yet. ClamAV gets it from database.clamav.net. Can this server reach that?", bad=True)
        return False
    return True


def known():
    try:
        return any(f.endswith((".cvd", ".cld", ".hdb", ".ndb")) for f in os.listdir(SIGNS))
    except OSError:
        return False


def scan(ui, folder, timeout=6 * 3600):
    """(worked, [(file, name of the virus)], how many files, what clamscan said)"""
    code, out = ui.capture(["sh", "-c", f"nice -n 10 clamscan -r -i --max-filesize=200M --max-scansize=400M {SKIP} -- {q(folder)}"], root=True, timeout=timeout)
    found = [(a, b) for a, b in re.findall(r"(?m)^(.+?): (.+) FOUND$", out)]
    n = re.search(r"Scanned files: (\d+)", out)
    return code in (0, 1) and bool(n), found, int(n.group(1)) if n else 0, out


@action("virus.scan")
@guided("Look for viruses", "Where")
def virus_scan(ui, w, target=None, **said):
    given = said.get("path") or target
    where = given or w.pick("Where", [("/home", "The files of people (/home)"), ("/srv", "/srv"), ("/var/www", "Websites (/var/www)"), ("/", "Everywhere   (can take hours)"), ("other", "Another folder")])
    folder = w.path("Folder", "Which folder?", "any", given=given) if where == "other" or given else where
    if not os.path.exists(folder):
        ui.say(f"There is no {folder} here.", bad=True)
        return
    if not scanner(ui):
        return
    ui.say(f"Looking through {folder}… That takes a few minutes, or longer when there is a lot.")
    ok, found, n, out = scan(ui, folder)
    if not ok:
        ui.fail("The search stopped", out.strip()[-600:])
        return
    if not found:
        ui.say(f"No virus in {folder}. {system.many(n, 'file')} checked.")
        return
    ui.page("Viruses found", table([(f, v) for f, v in found], ["File", "What it is"], of=lambda r: Thing("virusfile", r[0], what=r[1])) + f"\n\n{system.many(n, 'file')} checked. To make one harmless, type: lock a virus away",
            status=[(f"{system.many(len(found), 'file')} with a virus", "bad")])
    note(ui, found)


FOUND = "/var/lib/jpp/viruses.json"


def note(ui, found):
    ui.capture(["sh", "-c", f"install -d -m 755 /var/lib/jpp; cat > {FOUND}"], root=True, input_text=json.dumps(found))


def last_found():
    try:
        with open(FOUND) as f:
            return [(a, b) for a, b in json.load(f) if os.path.exists(a) or not os.access(os.path.dirname(a), os.X_OK)]
    except (OSError, ValueError):
        return []


@action("virus.lock")
@guided("Lock a virus away", "Which file")
def virus_lock(ui, w, target=None, **said):
    rows = last_found()
    file = target or w.pick("Which file", [(a, f"{a}   {b}") for a, b in rows] + ([("all", "All of them")] if len(rows) > 1 else []), empty="No virus was found the last time. To look again, type: look for viruses")
    files = [a for a, _ in rows] if file == "all" else [file]
    plan = [Run(f"install -d -m 700 {AWAY}")]
    for f in files:
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{hashlib.sha256(f.encode()).hexdigest()[:8]}"
        plan.append(Run(f"stat -c '%a %U:%G' {q(f)} > {AWAY}/{name}.was && echo {q(f)} >> {AWAY}/{name}.was && mv {q(f)} {AWAY}/{name} && chmod 000 {AWAY}/{name}", undo=f"mv {AWAY}/{name} {q(f)} && chmod $(sed -n '1s/ .*//p' {AWAY}/{name}.was) {q(f)} && rm -f {AWAY}/{name}.was", show=f"mv {q(f)} {AWAY}/{name}"))
    carry_out(ui, f"Lock {files[0] if len(files) == 1 else system.many(len(files), 'file')} away?", plan, "It is where nobody can open or start it. To see it: files that are locked away", ["A program that needs the file no longer works. If it was a mistake, undo brings it back."])


def locked_away(ui):
    ok, out = look(ui, "sh", "-c", f"cd {AWAY} 2>/dev/null && for f in *.was; do [ -e \"$f\" ] && echo \"${{f%.was}}|$(sed -n 2p \"$f\")\"; done", root=True)
    return [ln.split("|", 1) for ln in out.splitlines() if "|" in ln] if ok else []


@action("virus.away")
@guided("Files that are locked away", "Which file", "What to do")
def virus_away(ui, w, target=None, **said):
    rows = locked_away(ui)
    key = w.pick("Which file", [(a, f"{b}   since {a[:4]}-{a[4:6]}-{a[6:8]}") for a, b in rows], given=target, empty="Nothing is locked away.")
    file = dict(rows)[key]
    if w.pick("What to do", [("delete", "Delete it for good"), ("back", "Put it back, it was a mistake")]) == "delete":
        carry_out(ui, f"Delete {os.path.basename(file)} for good?", [Run(f"rm -f {AWAY}/{key} {AWAY}/{key}.was")], "It is deleted.", undoable=False)
        return
    carry_out(ui, f"Put {os.path.basename(file)} back?", [Run(f"[ ! -e {q(file)} ] && m=$(sed -n '1s/ .*//p' {AWAY}/{key}.was) && mv {AWAY}/{key} {q(file)} && chmod $m {q(file)} && rm -f {AWAY}/{key}.was", show=f"mv {AWAY}/{key} {q(file)}")],
              f"{file} is back.", ["ClamAV said that there is a virus in it."], undoable=False)


@action("virus.auto")
@guided("Look for viruses every night", "Where", "Time")
def virus_auto(ui, w, target=None, **said):
    if system.is_active("jpp-viruses.timer") == "active":
        carry_out(ui, "Stop looking for viruses every night?", untimed("jpp-viruses"), "j++ only looks for viruses when you say so.")
        return
    where = w.ask("Where", "Which folders? With spaces between them:", " ".join(f for f in ("/home", "/srv", "/var/www", "/tmp") if os.path.isdir(f)), check=lambda t: next((f"There is no folder {f}." for f in t.split() if not os.path.isdir(f)), None))
    from .jobs import clock, is_clock
    at = clock(w.ask("Time", "At what time?", "02:00", check=is_clock))
    if not scanner(ui):
        return
    from . import watch
    carry_out(ui, "Look for viruses every night?", timed("jpp-viruses", "Looks for viruses", f"--scan-viruses {where}", calendar=f"*-*-* {at}"), f"j++ looks through {where} every night at {at}.",
              ["A virus is reported, and stays where it is until you decide." if watch.settings() else "There are no alerts yet, so nobody hears about it. Type: set up alerts"])


def background(folders):
    """The search of every night."""
    ui, bad = Quiet(), []
    for f in folders:
        ok, found, n, _ = scan(ui, f)
        print(f"{f}: {n} files, {len(found)} with a virus" if ok else f"{f}: the search stopped")
        bad += found
    old = last_found()
    note(ui, bad)
    fresh = [r for r in bad if tuple(r) not in old]
    if fresh:
        tell(f"Viruses on {os.uname().nodename}", "\n".join(f"{a}: {b}" for a, b in fresh[:20]) + "\nIn j++, type: lock a virus away")


@action("virus.rootkit")
def rootkit(ui, target=None):
    if not need(ui, "chkrootkit", "chkrootkit looks for programs that hide on a server.", lean=True):
        return
    ui.say("Looking… That takes a minute.")
    code, out = ui.capture(["sh", "-c", "chkrootkit -q 2>/dev/null"], root=True, timeout=900)
    text = "\n".join(ln.rstrip() for ln in out.splitlines() if ln.strip() and not NORMAL.search(ln))
    bad = re.findall(r"(?m)^.*(?:INFECTED|Vulnerable|Trojan|rootkit).*$", text)
    ui.page("Hidden programs (rootkits)", ("## Look at these\n\n" + "\n".join(bad) + "\n\n" if bad else "Nothing that is known was found.\n\n") + ("## What else it noticed\n\nMost of this is normal.\n\n" + text if text and not bad else text if bad else "") +
            "\n\nA good one can hide from every program on the same server. When something is strange, check the disk from another system.", status=[("Look at this" if bad else "Nothing known found", "bad" if bad else "ok")])


NORMAL = re.compile(r"PACKET SNIFFER|systemd-networkd|NetworkManager|dhc(?:lient|pcd)|/usr/lib/(?:python3|ruby|node|debug|jvm|pymodules)|^WARNING: *$|\.(?:build-id|document|htaccess)|not tested")


# ---------- the alarm ----------

STORE = "/var/lib/jpp/filewatch.json"
CONF = "/etc/jpp/filewatch.json"
FOLDERS = ["/etc", "/usr/bin", "/usr/sbin", "/usr/local", "/usr/lib/systemd", "/boot", "/root/.ssh", "/opt"]
NOISE = re.compile(r"^/etc/(?:mtab|resolv\.conf|ld\.so\.cache|\.pwd\.lock|adjtime|cups/(?:subscriptions|printers)|jpp/(?:graphs|filewatch)|.*\.(?:swp|swx|dpkg-(?:new|tmp)|jpp)$|.*~$)|/__pycache__/|^/usr/local/(?:share/man|lib/python)|/\.git/|node_modules")


def look_at(folders):
    """{path: [checksum, rights, owner]} of every file."""
    out = {}

    def one(p):
        try:
            s = os.lstat(p)
            if os.path.islink(p):
                mark = "link to " + os.readlink(p)
            elif not os.path.isfile(p):
                return
            else:
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    while part := f.read(1 << 20):
                        h.update(part)
                mark = h.hexdigest()
            out[p] = [mark, oct(s.st_mode & 0o7777)[2:], f"{s.st_uid}:{s.st_gid}"]
        except OSError:
            pass
    for f in folders:
        if os.path.isfile(f):
            one(f)
        for at, dirs, files in os.walk(f):
            for name in files:
                p = os.path.join(at, name)
                if not NOISE.search(p):
                    one(p)
    return out


def from_debian(paths):
    """Those of the changed files that are exactly as Debian delivers them: an update brought them."""
    wanted, good = {p.lstrip("/"): p for p in paths}, set()
    wanted |= {p[4:].lstrip("/"): p for p in paths if p.startswith("/usr/")}             # packages list some of them without /usr
    info = "/var/lib/dpkg/info"
    for f in os.listdir(info):
        if f.endswith(".md5sums"):
            with open(os.path.join(info, f), errors="replace") as h:
                for ln in h:
                    mark, _, name = ln.rstrip("\n").partition("  ")
                    if name in wanted and mark == md5(wanted[name]):
                        good.add(wanted[name])
    return good


def md5(path):
    try:
        with open(path, "rb") as f:
            return hashlib.md5(f.read(), usedforsecurity=False).hexdigest()
    except OSError:
        return ""


def differences(old, new):
    """[(path, what happened)]"""
    rows = [(p, "is new") for p in new.keys() - old.keys()] + [(p, "is gone") for p in old.keys() - new.keys()]
    for p in new.keys() & old.keys():
        if new[p] != old[p]:
            rows.append((p, "was changed" if new[p][0] != old[p][0] else f"has other rights: {old[p][1]} became {new[p][1]}" if new[p][1] != old[p][1] else "has another owner"))
    if rows:
        good = from_debian([p for p, what in rows if what != "is gone"])
        rows = [r for r in rows if r[0] not in good]
    return sorted(rows)


def watched(ui=None):
    try:
        if ui:
            return json.loads(read(ui, CONF) or "null")
        with open(CONF) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def file_background(args):
    """--watch-files start: remember everything. --watch-files: compare, every hour. --watch-files show: print the changes."""
    conf = watched() or {"folders": FOLDERS}
    now = look_at(conf["folders"])
    if args[:1] == ["start"]:
        save({"files": now, "since": time.time(), "changes": []})
        print(f"{len(now)} files")
        return
    try:
        with open(STORE) as f:
            old = json.load(f)
    except (OSError, ValueError):
        save({"files": now, "since": time.time(), "changes": []})
        return
    rows = differences(old["files"], now)
    before = {c[0]: c for c in old["changes"]}
    stamp = time.strftime("%Y-%m-%d %H:%M")
    fresh = [(p, what) for p, what in rows if p not in before or before[p][1] != what or before[p][3] != now.get(p, [""])[0]]
    old["changes"] = [before[p] if (p, what) not in fresh else [p, what, stamp, now.get(p, [""])[0]] for p, what in rows]
    good = {p: v for p, v in now.items() if p not in {r[0] for r in rows}}          # what an update brought is the new normal
    old["files"] = good | {p: v for p, v in old["files"].items() if p in {r[0] for r in rows}}
    save(old)
    if args[:1] == ["show"]:
        print(json.dumps(old["changes"]))
    elif fresh:
        tell(f"Files changed on {os.uname().nodename}", "\n".join(f"{p} {what}" for p, what in fresh[:25]) + (f"\nand {len(fresh) - 25} more" if len(fresh) > 25 else "") + "\nWas that you? In j++, type: which files changed")


def save(data):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    fd = os.open(STORE + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(STORE + ".new", STORE)


@action("alarm.on")
@guided("Alarm when important files change", "Which folders")
def alarm_on(ui, w, target=None, **said):
    from .steps import SELF
    from . import watch
    if system.is_active("jpp-filewatch.timer") == "active":
        carry_out(ui, "Turn off the alarm for changed files?", untimed("jpp-filewatch"), "j++ no longer looks at the files.")
        return
    have = [f for f in FOLDERS if os.path.exists(f) or f == "/root/.ssh"]
    text = w.ask("Which folders", "Which folders? With spaces between them:", " ".join(have), check=lambda t: next((f"There is no {f}." for f in t.split() if not os.path.exists(f) and not f.startswith("/root")), None) if t.split() else "At least one.")
    plan = [Put(CONF, json.dumps({"folders": text.split()}) + "\n", "644"), *timed("jpp-filewatch", "Looks whether important files changed", "--watch-files", calendar="*:23"), Run(f"{SELF} --watch-files start", timeout=1800)]
    carry_out(ui, "Watch these files?", plan, "j++ remembers how the files are now, and looks every hour. To look at once: which files changed",
              ["Updates of Debian don't count: j++ compares with what Debian delivers.", "You get an alert when something changes." if watch.settings() else "There are no alerts yet, so you only see it when you look. Type: set up alerts"])


@action("alarm.show")
def alarm_show(ui, target=None):
    from .steps import SELF
    if system.is_active("jpp-filewatch.timer") != "active":
        ui.say("j++ doesn't watch the files yet. Type: alarm when important files change")
        return
    ui.say("Comparing…")
    ok, out = look(ui, "sh", "-c", f"{SELF} --watch-files show", root=True, timeout=1800)
    try:
        rows = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        ui.fail("The comparison didn't work", out)
        return
    if not rows:
        ui.say("No important file changed since you last said that all is right.")
        return
    ui.page("Changed files", table([(c[0], c[1], c[2]) for c in rows], ["File", "What happened", "Noticed"], of=lambda r: Thing("changedfile", r[0])) + "\n\nUpdates of Debian aren't in the list. All of this was you? Type: the changed files are right", status=[(system.many(len(rows), "changed file"), "warn")])


@action("alarm.ok")
@guided("The changed files are right")
def alarm_ok(ui, w, target=None, **said):
    from .steps import SELF
    if system.is_active("jpp-filewatch.timer") != "active":
        ui.say("j++ doesn't watch the files yet. Type: alarm when important files change")
        return
    carry_out(ui, "Are the files right as they are now?", [Run(f"cp -p {STORE} {STORE}.old", undo=f"mv {STORE}.old {STORE}"), Run(f"{SELF} --watch-files start", timeout=1800)], "From now on, j++ compares with how the files are now.", ["Look at the list first: which files changed"])
