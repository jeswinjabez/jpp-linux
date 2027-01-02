"""Users: people, groups, admin rights, passwords and login keys."""
import glob
import grp
import os
import pwd
import re
import struct
import time

from . import system
from .steps import (Put, Run, absolute, action, carry_out, guided, is_group, is_number, is_person, lines_of, look, need, people, q,
                    read, table)
from .things import Thing

SAFE = "/var/lib/jpp/people"            # what undo needs after somebody is removed; only admins can read it
SHELLS = {"bash": "/bin/bash", "zsh": "/usr/bin/zsh", "fish": "/usr/bin/fish", "sh": "/bin/sh"}
SYSTEM_GROUPS = ("sudo", "adm", "docker", "www-data", "systemd-journal", "libvirt", "sambashare", "plugdev")
MEANS = {"sudo": "admins", "adm": "may read logs", "docker": "runs containers, as strong as admin", "www-data": "the web server",
         "systemd-journal": "may read logs"}


def who(ui, w, given=None, name="Who", only=None, empty="There are no people here yet. Type: add a person"):
    """Ask for a person."""
    rows = [p for p in people() if not only or only(p[0])]
    known = [p[0] for p in rows]
    if given and given not in known and not only:
        try:
            if pwd.getpwnam(given).pw_uid >= 1000:
                return w.pick(name, [given], given=given)               # known to the company directory
        except KeyError:
            pass
    return w.pick(name, list(zip(known, lines_of([(p[0], p[1]) for p in rows]))), given=given, empty=empty)


def shadow(ui):
    """{name: the fields of its line with the password}. Empty without admin rights."""
    ok, out = look(ui, "getent", "shadow", root=True)
    return {ln.split(":")[0]: ln.split(":") for ln in out.splitlines() if ln.count(":") >= 8} if ok else {}


def locked(fields):
    """Closed as a whole, not only without a password."""
    return bool(fields) and fields[7].isdigit() and int(fields[7]) < time.time() / 86400


def password_state(fields):
    if not fields:
        return "?"
    if locked(fields):
        return "locked"
    if fields[1] == "":
        return "NO PASSWORD"
    if fields[1].startswith(("!", "*")):
        return "none" if fields[1] in ("!", "*", "!!", "!*") else "password off"
    if fields[2] == "0":
        return "must be changed"
    return "set"


def groups_of_all():
    """{name: its groups} for everybody, with one look at the list: asking for each takes long with thousands of people."""
    groups, found = grp.getgrall(), {}
    called = {g.gr_gid: g.gr_name for g in groups}
    for u in pwd.getpwall():
        found[u.pw_name] = [called[u.pw_gid]] if u.pw_gid in called else []
    for g in groups:
        for n in g.gr_mem:
            if g.gr_name not in found.setdefault(n, []):
                found[n].append(g.gr_name)
    return found


def groups_of(name):
    try:
        main = pwd.getpwnam(name).pw_gid
    except KeyError:
        return []
    ids = os.getgrouplist(name, main)
    return [g.gr_name for g in grp.getgrall() if g.gr_gid in ids]


# ---------- logins ----------

def sessions(ui):
    """[(person, since, from, how)] of everybody who is logged in now."""
    rows = []
    ok, out = look(ui, "loginctl", "list-sessions", "--no-legend", "--no-pager", timeout=5) if system.have("loginctl") else (False, "")
    for line in out.splitlines() if ok else []:
        one = line.split()[:1]
        ok, text = look(ui, "loginctl", "show-session", *one, "-p", "Name", "-p", "Timestamp", "-p", "RemoteHost", "-p", "TTY",
                        "-p", "Service", "-p", "State", "-p", "Class")
        p = dict(ln.split("=", 1) for ln in text.splitlines() if "=" in ln)
        if ok and p.get("Name") and not p.get("Class", "user").startswith(("manager", "background", "greeter")) and p.get("State") != "closing":
            rows.append((p["Name"], " ".join(p.get("Timestamp", "").split()[1:3])[:16], p.get("RemoteHost") or "here",
                         {"sshd": "remote login", "login": "at the machine", "cron": "a scheduled job"}.get(p.get("Service"), p.get("Service", ""))))
    if not rows and system.have("who"):
        ok, out = look(ui, "who")
        for line in out.splitlines():
            m = re.match(r"(\S+)\s+\S+\s+(.*?)\s*(?:\((.*)\))?$", line)
            if m:
                rows.append((m.group(1), m.group(2), m.group(3) or "here", ""))
    return rows


def logins(ui, name=None, most=400):
    """[(seconds, person, from, how)] of earlier logins, newest first."""
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "short-unix", "-n", str(most), "-g",
                   r"Accepted \w+.* for |session opened for user \S+\(?.* by (LOGIN|\S*\(uid=0\))", "-t", "sshd", "-t", "sshd-session",
                   "-t", "login", root=True, timeout=60)
    rows = []
    for line in out.splitlines() if ok else []:
        m = re.match(r"([\d.]+) .*?Accepted (\S+) for (\S+) from (\S+)", line)
        if m:
            rows.append((float(m.group(1)), m.group(3), m.group(4), "key" if m.group(2) == "publickey" else "password"))
            continue
        m = re.match(r"([\d.]+) \S+ login\[.*session opened for user (\w[\w.-]*)", line)
        if m:
            rows.append((float(m.group(1)), m.group(2), "here", "at the machine"))
    return sorted((r for r in rows if not name or r[1] == name), reverse=True)


def last_logins(ui):
    """{name: seconds of the last login}, from every place where Linux keeps it."""
    last = {}
    for when, name, _, _ in logins(ui, most=5000):
        last[name] = max(last.get(name, 0), when)
    size = 292                                          # one line of /var/log/lastlog: time, terminal, host
    try:
        with open("/var/log/lastlog", "rb") as f:
            for u in pwd.getpwall():
                if u.pw_uid < 10 ** 7:
                    f.seek(u.pw_uid * size)
                    raw = f.read(4)
                    if len(raw) == 4 and struct.unpack("i", raw)[0]:
                        last[u.pw_name] = max(last.get(u.pw_name, 0), struct.unpack("I", raw)[0])
    except OSError:
        pass
    for db in glob.glob("/var/lib/lastlog/lastlog2.db"):
        try:
            import sqlite3
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            for name, when in con.execute("SELECT Name, Time FROM Lastlog2"):
                last[name] = max(last.get(name, 0), when or 0)
            con.close()
        except Exception:
            pass
    for name, *_ in sessions(ui):
        last.setdefault(name, time.time())
    return last


def day(seconds):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds)) if seconds else "never"


# ---------- people ----------

@action("users.list")
def show(ui, target=None):
    last, state, admins = last_logins(ui), shadow(ui), system.admins()
    rows, all_ = [], groups_of_all()
    for name, full, home, shell in people():
        groups = [g for g in all_.get(name, []) if g != name and g != "users"]
        rows.append((name, full or "-", "admin" if name in admins else "", day(last.get(name)), password_state(state.get(name)), " ".join(groups)))
    ui.page("People", table(rows, ["Name", "Full name", "", "Last login", "Password", "Groups"],
                            of=lambda r: Thing("person", r[0], locked=None if r[4] == "?" else locked(state.get(r[0])))) or
            "There are no people here yet. Type: add a person")


def group_choices():
    """[(group, text)] that a new person can go into. "" is none, sudo makes an admin."""
    rows = [("", "No extra group   (a normal person)"), ("sudo", "sudo   (an admin, who may change everything on this server)")]
    own = {p[0] for p in people()}                                  # everybody has a group with their own name
    for g in sorted(grp.getgrall()):
        if g.gr_name != "sudo" and (g.gr_name in SYSTEM_GROUPS or 1000 <= g.gr_gid < 60000 and g.gr_name not in own):
            inside = [m for m in g.gr_mem if m]
            note = MEANS.get(g.gr_name) or (", ".join(inside[:4]) + (" and more" if len(inside) > 4 else "") if inside else "nobody is in it yet")
            rows.append((g.gr_name, f"{g.gr_name}   ({note})"))
    return rows


@action("users.add")
@guided("Add a person", "Login name", "Full name", "Group", "Password")
def add(ui, w, target=None, **said):
    taken = {u.pw_name for u in pwd.getpwall()}
    name = w.ask("Login name", "In small letters, like anita.", given=(said.get("person") or target or "").lower() or None,
                 check=lambda t: is_person(t) or (f"There's already somebody called {t}." if t in taken else None))
    full = w.ask("Full name", "Like Anita Rao.", optional=True, check=lambda t: "Leave out : and , please." if re.search(r"[:,\n]", t) else None)
    group = w.pick("Group", group_choices(), given=said.get("group"))
    word, made = w.password()
    change = w.yes("At the first login", "They choose their own password at the first login", "They keep this password") if made else False
    home = f"/home/{name}"
    plan = [Run(f"useradd -m -s /bin/bash -c {q(full)} {name}",
                undo=f"userdel {name}; if [ -d {home} ]; then mv {home} {home}.removed-$(date +%Y%m%d-%H%M%S); fi"),
            Run(["chpasswd"], data=f"{name}:{word}\n", show="chpasswd   (with the password)")]
    if group:
        plan.append(Run(f"usermod -aG {group} {name}"))
    if change:
        plan.append(Run(f"chage -d 0 {name}"))
    may = {"": "", "sudo": " and may change everything on this server"}.get(group, f" and is in the group {group}")
    if carry_out(ui, f"Add {name}?", plan, f"{name} can log in now.", [f"{full or name} gets a home folder in {home}{may}."], undo_what=f"Remove {name} again"):
        port = max(system.ssh_ports())
        ip = (system.run(["hostname", "-I"])[1].split() or ["ADDRESS"])[0]
        ui.page(f"{name} can log in now", table([("Server", ip), ("Port", port), ("Login name", name), ("Password", word if made else "the one you typed")])
                + ("\n\nThey choose their own password at the first login." if change else "") +
                ("\n\nWrite the password down now. j++ doesn't keep it." if made else "") + f"\n\nNext: add a key for {name}, or add {name} to a group")


# Ask nicely, wait a few seconds, then force it. It only worked when nothing is left.
CLOSE = "loginctl terminate-user {0} 2>/dev/null; pkill -u {0}; for i in 1 2 3 4 5 6 7 8 9 10; do pgrep -u {0} >/dev/null || exit 0; sleep 0.3; done; pkill -KILL -u {0}; sleep 0.5; ! pgrep -u {0} >/dev/null"


def end_sessions(name):
    """Close everything of this person, and leave no failed service behind."""
    uid = pwd.getpwnam(name).pw_uid
    return [Run(CLOSE.format(name), show=f"loginctl terminate-user {name}; pkill -KILL -u {name}", fine=True), Run(f"systemctl reset-failed user@{uid}", fine=True)]


@action("users.lock")
@guided("Lock or unlock", "Who")
def lock(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    state = shadow(ui)
    wants = "unlock" if re.search(r"\b(unlock|enable)\b", words) else "lock" if re.search(r"\b(lock|block|stop|disable)\b", words) else None
    name = who(ui, w, said.get("person") or target)
    closed = locked(state.get(name))
    if wants == "lock" and closed or wants == "unlock" and not closed:
        if closed:
            ui.say(f"{name} is locked already.")
        else:
            tries = [Run(f"faillock --user {name} --reset")] if system.have("faillock") else []
            if tries and carry_out(ui, f"Let {name} try again?", tries, f"{name} can log in again.", ["The account isn't locked. This forgets the wrong passwords."]):
                return
            ui.say(f"{name} isn't locked. For a new password, type: reset password of {name}")
        return
    if not closed and name == system.me():
        ui.say("That's you. You can't lock yourself out.", bad=True)
        return
    if closed:
        plan = [Run(f"usermod -e '' {name}", undo=f"usermod -e 1 {name}")]
        if system.have("faillock"):
            plan.append(Run(f"faillock --user {name} --reset", fine=True))
        carry_out(ui, f"Unlock {name}?", plan, f"{name} can log in again.")
    else:
        before = state.get(name, [""] * 9)[7]
        end = time.strftime("%Y-%m-%d", time.gmtime(int(before) * 86400)) if before.isdigit() else ""
        carry_out(ui, f"Lock {name}?", [Run(f"usermod -e 1 {name}", undo=f"usermod -e {q(end)} {name}")] + end_sessions(name), f"{name} is locked.",
                  [f"{name} can't log in any more, not with a password and not with a key. Running programs of {name} are closed.",
                   "Files and groups stay as they are."], undo_what=f"Unlock {name}")


@action("users.remove")
@guided("Remove a person", "Who", "Their files")
def remove(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    if name == system.me():
        ui.say("That's you. Another admin has to do that.", bad=True)
        return
    u = pwd.getpwnam(name)
    has_home = os.path.isdir(u.pw_dir) and u.pw_dir.startswith(("/home/", "/srv/", "/var/home/"))
    files = w.pick("Their files", [("keep", f"Keep them in {u.pw_dir}"), ("pack", "Pack them into one file, and remove the folder"),
                                   ("delete", "Delete them for good")]) if has_home else "keep"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    old, packed = f"{SAFE}/{name}-{stamp}", f"/var/backups/jpp/home-{name}-{stamp}.tar.gz"
    others = ",".join(g for g in groups_of(name) if grp.getgrnam(g).gr_gid != u.pw_gid)
    own = grp.getgrgid(u.pw_gid).gr_name if any(g.gr_gid == u.pw_gid for g in grp.getgrall()) else name
    back = f"getent group {q(own)} >/dev/null || groupadd -g {u.pw_gid} {q(own)}; " \
           f"useradd -M -u {u.pw_uid} -g {u.pw_gid} -d {q(u.pw_dir)} -s {q(u.pw_shell)} -c {q(u.pw_gecos)}" + \
           (f" -G {q(others)}" if others else "") + f" {name} && cut -d: -f1,2 {old} | chpasswd -e"
    plan = [Run(f"install -d -m 700 {SAFE} && umask 077 && getent shadow {name} > {old}")]
    if files == "pack":
        plan.append(Run(f"install -d -m 700 /var/backups/jpp && umask 077 && tar -czf {packed} -C / {q(u.pw_dir.lstrip('/'))}", timeout=None))
    from .shares import with_password
    if system.have("pdbedit") and name in with_password(ui):
        plan.append(Run(f"umask 077 && pdbedit -L -w -u {name} > {old}.smb && smbpasswd -x {name}", undo=f"pdbedit -i smbpasswd:{old}.smb", show=f"smbpasswd -x {name}   (the password for shared folders)"))
    plan += end_sessions(name) + [Run(f"userdel {name}", undo=back)]
    if files == "pack":
        plan.append(Run(f"rm -rf {q(u.pw_dir)}", undo=f"tar -xzf {packed} -C /", timeout=None))
    if files == "delete":
        plan.append(Run(f"rm -rf {q(u.pw_dir)}", timeout=None))
    lines = [f"{name} can't log in any more, and running programs of {name} are closed.",
             {"keep": f"The files stay in {u.pw_dir}.", "pack": f"The files go into {packed}.",
              "delete": f"Everything in {u.pw_dir} is deleted for good."}[files]]
    carry_out(ui, f"Remove {name}?", plan, f"{name} is removed.", lines, level=2 if files == "delete" else 1, name=name,
              undo_what=f"Bring {name} back")


@action("users.who")
def online(ui, target=None):
    rows = sessions(ui)
    known = {p[0] for p in people()}
    ui.page("Logged in now", table(rows, ["Person", "Since", "From", "How"], of=lambda r: Thing("person", r[0]) if r[0] in known else None) or "Nobody else is logged in.")


@action("users.details")
@guided("Details of a person", "Who")
def details(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    u, f = pwd.getpwnam(name), shadow(ui).get(name)
    keys = [ln for ln in (read(ui, f"{u.pw_dir}/.ssh/authorized_keys") or "").splitlines() if ln.strip() and not ln.startswith("#")]
    now = [f"since {s[1]} from {s[2]}" for s in sessions(ui) if s[0] == name]
    ok, size = look(ui, "du", "-sxB1", u.pw_dir, root=True, timeout=60)
    ok2, running = look(ui, "ps", "-u", name, "-o", "comm=")
    from . import roles
    rows = [("Login name", name), ("Full name", u.pw_gecos.split(",")[0] or "-"), ("Admin", "yes" if name in system.admins() else "no"),
            ("Role in j++", roles.of(name) or "-"), ("Groups", " ".join(groups_of(name))), ("Logged in now", ", ".join(now) or "no"),
            ("Last login", day(last_logins(ui).get(name))), ("Password", password_state(f)),
            ("Password changed", time.strftime("%Y-%m-%d", time.gmtime(int(f[2]) * 86400)) if f and f[2].isdigit() and f[2] != "0" else "-"),
            ("Password lasts", f"{f[4]} days" if f and f[4].isdigit() and int(f[4]) < 9999 else "always"),
            ("Account ends", time.strftime("%Y-%m-%d", time.gmtime(int(f[7]) * 86400)) if f and f[7].isdigit() else "never"),
            ("Login keys", str(len(keys))), ("Home folder", f"{u.pw_dir}" + (f" ({system.gigabytes(int(size.split()[0]))})" if ok and size[:1].isdigit() else "")),
            ("Shell", u.pw_shell), ("Programs running", " ".join(sorted(set(running.split()))[:12]) or "none"), ("Number", str(u.pw_uid))]
    ui.page(f"About {name}", table(rows), things=Thing("person", name, locked=f and locked(f)))


@action("users.edit")
@guided("Change name or shell", "Who", "What")
def edit(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    u, words = pwd.getpwnam(name), getattr(ui, "typed", "").lower()
    what = w.pick("What", [("name", f"Full name   {u.pw_gecos.split(',')[0]}"), ("shell", f"Shell   {u.pw_shell}")],
                  given="shell" if "shell" in words else "name" if "name" in words else None)
    if what == "name":
        full = w.ask("Full name", "Full name:", u.pw_gecos.split(",")[0], check=lambda t: "Leave out : and , please." if re.search(r"[:,]", t) else None)
        carry_out(ui, f"Change the full name of {name}?", [Run(f"usermod -c {q(full)} {name}", undo=f"usermod -c {q(u.pw_gecos)} {name}")], f"{name} is {full} now.")
        return
    options = [(p, f"{p}   ({n})") for n, p in SHELLS.items() if os.path.exists(p)] + [("/usr/sbin/nologin", "None   (can't use the command line)")]
    shell = w.pick("Which shell", options)
    if shell.endswith("nologin") and name == system.me():
        ui.say("That's you. You can't lock yourself out.", bad=True)
        return
    carry_out(ui, f"Change the shell of {name}?", [Run(f"usermod -s {shell} {name}", undo=f"usermod -s {q(u.pw_shell)} {name}")],
              f"{name} gets {shell} from the next login on.")


@action("users.logout")
@guided("Log someone out", "Who")
def logout(ui, w, target=None, **said):
    here = {s[0] for s in sessions(ui)}
    name = said.get("person") or target
    if name and name not in here:
        try:
            alive = pwd.getpwnam(name).pw_uid >= 1000 and system.run(["pgrep", "-c", "-u", name])[1].strip()
        except KeyError:
            alive = ""
        if (alive or "0") == "0":
            ui.say(f"{name} isn't logged in.")
            return
        carry_out(ui, f"Close the programs of {name}?", [Run(CLOSE.format(name), show=f"pkill -u {name}")], f"The programs of {name} are closed.",
                  [f"{name} isn't logged in, but still has {alive} program{'s' if alive != '1' else ''} running. Work that isn't saved is lost."])
        return
    name = w.pick("Who", sorted(here - {system.me()}), given=name if name in here - {system.me()} else None, empty="Nobody else is logged in.")
    carry_out(ui, f"Log {name} out?", [Run(CLOSE.format(name), show=f"loginctl terminate-user {name}")], f"{name} is logged out.",
              [f"All programs of {name} are closed. Work that isn't saved is lost. {name} can log in again."])


def date_of(text):
    """A date typed by a person, as 2026-12-31, or None."""
    text = re.sub(r"^(in|on|after)\s+", "", text.strip().lower())
    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", text)
    if m:                                               # day first, as most of the world writes it
        text = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    code, out = system.run(["date", "-d", text, "+%F"], plain=True)
    return out.strip() if code == 0 and text else None


@action("users.expire")
@guided("Account that ends on a date", "Who", "Last day")
def expire(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    f = shadow(ui).get(name, [""] * 9)
    old = time.strftime("%Y-%m-%d", time.gmtime(int(f[7]) * 86400)) if f[7].isdigit() else ""
    text = w.ask("Last day", "Last day, like 31 dec 2026 or in 30 days (or: never):", given=said.get("date"),
                 check=lambda t: None if t.lower() == "never" or (date_of(t) or "") > time.strftime("%Y-%m-%d") else "Give a day after today, like: 31 dec 2026")
    end = "" if text.lower() == "never" else date_of(text)
    carry_out(ui, f"End the account of {name} on {end}?" if end else f"Let the account of {name} go on?",
              [Run(f"usermod -e {q(end)} {name}", undo=f"usermod -e {q(old)} {name}")],
              f"{name} can log in until {end}." if end else f"The account of {name} has no end date.", ["The files stay after that day."] if end else [])


@action("users.idle")
def idle(ui, target=None):
    last, state, admins = last_logins(ui), shadow(ui), system.admins()
    rows = [(n, day(last.get(n)), password_state(state.get(n)), "admin" if n in admins else "")
            for n, *_ in people() if last.get(n, 0) < time.time() - 90 * 86400]
    ui.page("Not logged in for 90 days", table(rows, ["Name", "Last login", "Password", ""], of="person") + "\n\nTo close one, type: lock NAME" if rows else
            "Everybody logged in during the last 90 days.")


@action("users.rename")
@guided("Change a login name", "Who", "New name")
def rename(ui, w, target=None, **said):
    old = who(ui, w, said.get("person") or target)
    new = w.ask("New name", f"New login name for {old}:", given=said.get("name"),
                check=lambda t: is_person(t) or (f"There's already somebody called {t}." if any(u.pw_name == t for u in pwd.getpwall()) else None))
    if old == system.me() or any(s[0] == old for s in sessions(ui)):
        ui.say("That's you. Another admin has to do that." if old == system.me() else f"{old} is logged in now. First: log out {old}", bad=True)
        return
    u, home = pwd.getpwnam(old), f"/home/{new}"
    plan = [Run(f"usermod -l {new} {old}", undo=f"usermod -l {old} {new}")]
    if any(g.gr_name == old for g in grp.getgrall()):
        plan.append(Run(f"groupmod -n {new} {old}", undo=f"groupmod -n {old} {new}"))
    if u.pw_dir == f"/home/{old}" and not os.path.exists(home):
        plan.append(Run(f"usermod -d {home} -m {new}", undo=f"usermod -d /home/{old} -m {new}"))
    carry_out(ui, f"Rename {old} to {new}?", plan, f"{old} is called {new} now.", ["The password, files and groups stay the same."])


@action("users.many")
@guided("Add many people", "Names", "Group")
def many(ui, w, target=None, **said):
    def names_of(text):
        if "/" in text:
            text = read(ui, absolute(text)) or ""
        return [n for n in re.split(r"[\s,;]+", text.lower()) if n]

    def check(text):
        names, taken = names_of(text), {u.pw_name for u in pwd.getpwall()}
        big = next((n for n in re.split(r"[\s,;]+", text) if n != n.lower()), None) if "/" not in text else None
        if big:
            return f"{big}: login names have small letters only. With a space between, each word is a person of its own."
        if not names:
            return "I found no names. Type them with spaces between, or the path of a file with one name per line."
        return next((f"{n}: {is_person(n)}" for n in names if is_person(n)), None) or \
            next((f"There's already somebody called {n}." for n in names if n in taken), None)
    names = list(dict.fromkeys(names_of(w.ask("Names", "The login names, or the path of a file with them:", check=check))))
    group = w.ask("Group", "Put them all in a group?", optional=True, check=lambda t: is_group(t))
    from .steps import strong_password
    words = {n: strong_password() for n in names}
    plan = [Run(f"getent group {group} >/dev/null || groupadd {group}")] if group else []
    for n in names:
        plan.append(Run(f"useradd -m -s /bin/bash {'-G ' + group + ' ' if group else ''}{n}",
                        undo=f"userdel {n}; if [ -d /home/{n} ]; then mv /home/{n} /home/{n}.removed-$(date +%Y%m%d-%H%M%S); fi"))
    plan.append(Run(["chpasswd"], data="".join(f"{n}:{words[n]}\n" for n in names), show="chpasswd   (with the passwords)"))
    plan.append(Run("; ".join(f"chage -d 0 {n}" for n in names)))
    if carry_out(ui, f"Add {len(names)} {'person' if len(names) == 1 else 'people'}?", plan, f"{len(names)} {'person' if len(names) == 1 else 'people'} can log in now.", [", ".join(names), "Each gets a password of their own, to change at the first login."]):
        ui.page("Their passwords", table([(n, words[n]) for n in names], ["Login name", "Password"]) + "\n\nWrite them down now. j++ doesn't keep them.")


# ---------- groups ----------

def groups():
    """[(name, people in it)]: groups of people first, then the useful ones of the system."""
    rows = {}
    main = {}
    for u in pwd.getpwall():
        main.setdefault(u.pw_gid, []).append(u.pw_name)
    own = {u.pw_name for u in pwd.getpwall()}
    for g in grp.getgrall():
        if 1000 <= g.gr_gid < 60000 and not (g.gr_name in own and not g.gr_mem) or g.gr_name in SYSTEM_GROUPS or g.gr_gid >= 100000:
            rows[g.gr_name] = sorted(set(g.gr_mem) | set(main.get(g.gr_gid, [])))
    return sorted(rows.items(), key=lambda r: (r[0] in SYSTEM_GROUPS, r[0]))


def group(ui, w, given=None, name="Which group", only=None):
    rows = [(g, m) for g, m in groups() if not only or only(g)]
    if given and given not in [g for g, _ in rows] and any(g.gr_name == given for g in grp.getgrall()) and not only:
        return w.pick(name, [given], given=given)
    return w.pick(name, list(zip([g for g, _ in rows], lines_of([(g, MEANS.get(g, " ".join(m)) or "nobody yet") for g, m in rows]))), given=given,
                  empty="There are no groups yet. Type: create a group")


@action("groups.list")
def group_list(ui, target=None):
    ui.page("Groups", table([(g, " ".join(m) or "nobody", MEANS.get(g, "")) for g, m in groups()], ["Group", "Who is in it", ""], of="group"))


@action("groups.join")
@guided("Add a person to a group", "Who", "Which group")
def join(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    g = group(ui, w, said.get("group"))
    if g in groups_of(name):
        ui.say(f"{name} is in {g} already.")
        return
    lines = [f"In the group {g}, people {MEANS[g] if g != 'sudo' else 'are admins and may change everything'}."] if g in MEANS and g != "www-data" else []
    carry_out(ui, f"Add {name} to {g}?", [Run(f"gpasswd -a {name} {g}", undo=f"gpasswd -d {name} {g}")], f"{name} is in {g} now. It counts from the next login on.", lines)


@action("groups.leave")
@guided("Take a person out of a group", "Who", "Which group")
def leave(ui, w, target=None, **said):
    members = dict(groups()).get(said.get("group")) if not (said.get("person") or target) else None
    if members is not None:                             # the group is known already, so only who is in it can leave
        own = grp.getgrnam(said["group"]).gr_mem
        name = w.pick("Who", [n for n in members if n in own], empty=f"Nobody can leave {said['group']}: it is empty, or the main group of who is in it.")
    else:
        name = who(ui, w, said.get("person") or target)
    main = grp.getgrgid(pwd.getpwnam(name).pw_gid).gr_name
    g = w.pick("Which group", [x for x in groups_of(name) if x != main], given=said.get("group"), empty=f"{name} is in no other group.")
    carry_out(ui, f"Take {name} out of {g}?", [Run(f"gpasswd -d {name} {g}", undo=f"gpasswd -a {name} {g}")], f"{name} isn't in {g} any more. It counts from the next login on.")


@action("groups.add")
@guided("Create a group", "Name", "Who is in it")
def group_add(ui, w, target=None, **said):
    name = w.ask("Name", "Name of the new group:", given=(said.get("group") or target or "").lower() or None,
                 check=lambda t: is_group(t) or (f"There's already a group called {t}." if any(g.gr_name == t for g in grp.getgrall()) else None))
    known = {p[0] for p in people()}
    text = w.ask("Who is in it", "Who is in it? Names with a space between them:", optional=True,
                 check=lambda t: next((f"There's no {n} here." for n in re.split(r"[\s,]+", t) if n and n not in known), None))
    members = [n for n in re.split(r"[\s,]+", text) if n]
    carry_out(ui, f"Create the group {name}?", [Run(f"groupadd {name}", undo=f"groupdel {name}")] + [Run(f"gpasswd -a {n} {name}") for n in members],
              f"The group {name} is there" + (f", with {' and '.join(members)}." if members else ". Next: add someone to a group"))


@action("groups.show")
@guided("Who is in a group", "Which group")
def group_show(ui, w, target=None, **said):
    if said.get("person"):                                      # "which groups is hanna in"
        name = who(ui, w, said["person"])
        ui.page(f"The groups of {name}", table([(g, MEANS.get(g, "")) for g in groups_of(name)], ["Group", "What it may do"], of="group"), things=Thing("person", name))
        return
    g = group(ui, w, said.get("group") or target)
    members = dict(groups()).get(g) or grp.getgrnam(g).gr_mem
    known = {p[0] for p in people()}
    ui.page(f"The group {g}", (MEANS[g].capitalize() + ".\n\n" if g in MEANS else "") +
            (table([(n,) for n in members], of=lambda r: Thing("person", r[0]) if r[0] in known else None) or "Nobody is in it."))


@action("groups.folders")
@guided("Folders a group can reach", "Which group")
def group_folders(ui, w, target=None, **said):
    from .files import SKIP
    g = group(ui, w, said.get("group") or target)
    ui.say(f"Looking for folders of {g}...")
    ok, out = look(ui, "find", "/", *SKIP, "-xdev", "-type", "d", "-group", g, "-printf", "%m\\t%p\\n", "-prune", root=True, timeout=120)
    rows = [(p, "read and change" if m.zfill(3)[-2] in "2367" else "read" if m.zfill(3)[-2] in "45" else "nothing") for m, p in (ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)]
    places = [p for p in ("/srv", "/home", "/var/www", "/opt", "/data", "/mnt", "/media") if os.path.isdir(p)]
    if system.have("getfacl") and places:
        ok, out = look(ui, "getfacl", "-Rsp", *places, root=True, timeout=120)
        found, above = {}, "\0"
        for part in out.split("\n\n"):
            m, r = re.search(r"(?m)^# file: (.*)", part), re.search(rf"(?m)^group:{re.escape(g)}:(\S+)", part)
            if m and r and not m.group(1).startswith(above.rstrip("/") + "/"):          # what is inside a folder on the list isn't told again
                above = m.group(1)
                found[above] = "read and change" if "w" in r.group(1) else "read"
        rows += [(p, may) for p, may in found.items() if p not in [r[0] for r in rows]]
    ui.page(f"Folders the group {g} can reach", table(sorted(rows)[:300], ["Folder", "May"], of=lambda r: Thing("folder", r[0], title=os.path.basename(r[0]) or r[0]))
            or f"No folder is only for the group {g}. Its people can open what everybody can open.", things=None if rows else Thing("group", g))


@action("groups.rename")
@guided("Rename a group", "Which group", "New name")
def group_rename(ui, w, target=None, **said):
    from . import roles
    g = said.get("group") or target
    if g and g in SYSTEM_GROUPS:
        ui.say(f"The server itself needs the group {g}, so it keeps its name.", bad=True)
        return
    g = group(ui, w, g, only=lambda x: x not in SYSTEM_GROUPS and 1000 <= grp.getgrnam(x).gr_gid < 60000)
    new = w.ask("New name", f"New name for {g}:", given=said.get("name"),
                check=lambda t: is_group(t) or (f"There's already a group called {t}." if any(x.gr_name == t for x in grp.getgrall()) else None))
    plan, data = [Run(f"groupmod -n {new} {q(g)}", undo=f"groupmod -n {q(g)} {new}")], roles.load()
    lines = ["The people in it and its files stay."]
    if g in data["groups"]:
        data["groups"][new] = data["groups"].pop(g)
        plan += roles.steps(data)
        lines.append(f"Its role in j++ ({data['groups'][new]}) goes along.")
    carry_out(ui, f"Rename the group {g} to {new}?", plan, f"The group {g} is called {new} now.", lines + ["Settings of other programs that name the group, like a shared folder, still have the old name."])


@action("groups.remove")
@guided("Remove a group", "Which group")
def group_remove(ui, w, target=None, **said):
    g = said.get("group") or target
    if g and g in SYSTEM_GROUPS:
        ui.say(f"The server itself needs the group {g}, so it stays.", bad=True)
        return
    g = group(ui, w, g, only=lambda x: x not in SYSTEM_GROUPS and grp.getgrnam(x).gr_gid >= 1000)
    data = grp.getgrnam(g)
    main = [u.pw_name for u in pwd.getpwall() if u.pw_gid == data.gr_gid]
    if main:
        ui.say(f"{g} is the main group of {' and '.join(main)}, so it can't be removed.", bad=True)
        return
    back = f"groupadd -g {data.gr_gid} {g}" + (f" && gpasswd -M {','.join(data.gr_mem)} {g}" if data.gr_mem else "")
    carry_out(ui, f"Remove the group {g}?", [Run(f"groupdel {g}", undo=back)], f"The group {g} is removed.",
              [f"In it: {', '.join(data.gr_mem) or 'nobody'}. These people stay.", "Files that belong to the group stay too."])


# ---------- admin rights ----------

@action("admin.list")
def admin_list(ui, target=None):
    state, last = shadow(ui), last_logins(ui)
    rows = [(n, password_state(state.get(n)), day(last.get(n))) for n in sorted(system.admins())]
    root = password_state(state.get("root"))
    ui.page("Admins", (table(rows, ["Name", "Password", "Last login"], of="admin") or "Nobody is in the group sudo.") +
            f"\n\nroot, the built-in admin: {'can log in with a password' if root == 'set' else 'has no password, so it cannot log in with one'}"
            "\n\nOthers can have a few admin rights of their own. To see those, type: show admin rules")


@action("admin.give")
@guided("Make someone an admin", "Who")
def admin_give(ui, w, target=None, **said):
    admins = system.admins()
    name = who(ui, w, said.get("person") or target, only=None if said.get("person") or target else lambda n: n not in admins,
               empty="Everybody here is an admin already.")
    if name in admins:
        ui.say(f"{name} is an admin already.")
        return
    if not need(ui, "sudo", "sudo lets admins do their work without the password of root.", "sudo"):
        return
    carry_out(ui, f"Make {name} an admin?", [Run(f"usermod -aG sudo {name}", undo=f"gpasswd -d {name} sudo")],
              f"{name} is an admin now, from the next login on.", [f"{name} may then change and delete everything on this server."])


@action("admin.take")
@guided("Take admin rights away", "Who")
def admin_take(ui, w, target=None, **said):
    name = w.pick("Who", sorted(system.admins()), given=said.get("person") or target, empty="Nobody is in the group sudo.")
    group_ = next((g for g in ("sudo", "admin", "wheel") if g in groups_of(name)), "sudo")
    carry_out(ui, f"Take the admin rights of {name} away?", [Run(f"gpasswd -d {name} {group_}", undo=f"gpasswd -a {name} {group_}")],
              f"{name} isn't an admin any more, from the next login on.", ["The account and its files stay."])


STRONG = {"vi", "vim", "nvim", "nano", "less", "more", "man", "find", "awk", "gawk", "perl", "python3", "python", "ruby", "bash", "sh", "zsh", "dash",
          "tar", "zip", "apt", "apt-get", "dpkg", "tee", "cp", "mv", "dd", "env", "xargs", "docker", "podman", "git", "chmod", "chown", "visudo",
          "su", "sudo", "rsync", "scp", "ssh", "tmux", "screen", "watch", "crontab", "mount", "systemctl", "ed", "sed", "nmap", "ftp"}


@action("admin.one")
@guided("Allow just one admin command", "Who", "What", "Password")
def admin_one(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    service = said.get("service")
    kind = w.pick("What", [("service", "Start, stop and restart one service"), ("other", "Another command")], given="service" if service else None)
    warn = []
    if kind == "service":
        rows = [r[0] for r in system.list_services() if not re.match(r"systemd-|initrd|emergency|rescue|getty|user@|user-runtime|.*@|plymouth|modprobe|ldconfig|e2scrub", r[0])]
        service = w.pick("Which service", rows, given=(service or "").removesuffix(".service") or None)
        commands = [f"/usr/bin/systemctl {v} {service}{end}" for v in ("start", "stop", "restart", "reload") for end in ("", ".service")]
        what, how = f"start, stop and restart {service}", f"sudo systemctl restart {service}"
    else:
        def check(t):
            path = t.split()[0]
            found = path if path.startswith("/") else system.run(["sh", "-c", f"command -v {q(path)}"])[1].strip()
            if not found.startswith("/") or not os.path.exists(found):
                return f"There's no program called {path}."
            return "Leave out wildcards, commas and quotes. Give the exact command." if re.search(r"[*?,:=\\\"'\[\]!]", t) else None
        text = w.ask("The command", "The exact command, like: apt-get update", check=check)
        first, *rest = text.split()
        program = first if first.startswith("/") else system.run(["sh", "-c", f"command -v {q(first)}"])[1].strip()
        commands = [" ".join([program] + rest) if rest else f'{program} ""']
        what, how = f"run {text}", f"sudo {text}"
        if os.path.basename(program) in STRONG:
            warn = [f"Careful: with {os.path.basename(program)} a clever person can often do anything as admin.", ""]
    ask = w.yes("Password", "Ask for their own password each time", "Never ask, for scripts")
    file = "/etc/sudoers.d/jpp-one-" + re.sub(r"[^a-z0-9_-]", "-", name)
    old = read(ui, file) or "# Written by j++: single admin commands.\n"
    text = old.rstrip("\n") + f"\n{name} ALL=(root) {'' if ask else 'NOPASSWD: '}{', '.join(commands)}\n"
    carry_out(ui, f"Let {name} do this as admin?", [Put(file, text, "440"), Run(f"visudo -cf {file}")], f"{name} can {what} now, with: {how}", warn + [f"{name} may {what}, and nothing else."])


@action("admin.rules")
def rules(ui, target=None):
    ok, names = look(ui, "find", "/etc/sudoers", "/etc/sudoers.d", "-type", "f", root=True)
    out = []
    for path in names.split() if ok else []:
        text = re.sub(r"\\\n\s*", " ", read(ui, path) or "")
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#") and not ln.startswith("Defaults")]
        out += [f"## {path}"] + (lines or ["(nothing)"]) + [""]
    ui.page("Admin rules", "\n".join(out) + "\nA name with % in front is a group. NOPASSWD means that no password is asked." if out else
            "Only admins may see these rules.")


@action("admin.can")
@guided("What a person may do as admin", "Who")
def admin_can(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    if name in system.admins():
        text = f"{name} is an admin, and may change and delete everything on this server.\n\nThey type sudo in front of a command, and then their own password. In j++ they only give the password."
    else:
        text = f"{name} isn't an admin."
    ok, out = look(ui, "sudo", "-l", "-U", name, root=True)
    may = re.split(r"may run the following commands.*:\n", out)
    if len(may) > 1:
        rules_ = [re.sub(r"\s+", " ", ln).strip() for ln in may[1].splitlines() if ln.strip()]
        text += "\n\nWhat Linux allows them to run as admin:\n\n" + "\n".join("    " + r + ("   (everything)" if re.fullmatch(r"\(ALL( : ALL)?\)( NOPASSWD:)? ALL", r) else "") for r in rules_)
    from . import roles
    if roles.of(name):
        text += f"\n\nRole in j++: {roles.of(name)}, {roles.NAMES[roles.of(name)]}."
    ui.page(f"What {name} may do", text, things=Thing("admin" if name in system.admins() else "person", name))


@action("admin.log")
def admin_log(ui, target=None, **said):
    """target: one person, or everybody."""
    only = said.get("person") or target
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "short-iso", "-n", "2000", "-t", "sudo", "-g", "COMMAND=", root=True)
    rows = []
    for ln in out.splitlines() if ok else []:
        m = re.match(r"(\S+)T(\d\d:\d\d).*?sudo\S*:\s+(\S+) : .*?(command not allowed|incorrect password[^;]*)?.*COMMAND=(.*)", ln)
        if m and not re.search(r"^(/usr)?/bin/(true|cat|test|passwd -S|journalctl)\b|/usr/sbin/ufw status", m.group(5)):
            if only in (None, m.group(3)):
                rows.append((m.group(1), m.group(2), m.group(3), "REFUSED " + m.group(5) if m.group(4) else m.group(5)))
    admins = system.admins()
    ui.page(f"What {only} did as admin (newest first)" if only else "What admins did (newest first)",
            table(rows[::-1][:300], ["Day", "Time", "Who", "Command"], of=lambda r: Thing("admin", r[2]) if r[2] in admins else None) or "Nothing found.")


# ---------- passwords ----------

def keep_password(name):
    """Remember the old password (its scrambled form, for admins only), so undo can put it back."""
    file = f"{SAFE}/{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    return Run(f"install -d -m 700 {SAFE} && umask 077 && getent shadow {name} > {file}", show=f"(remember the old password of {name})"), \
        f"cut -d: -f1,2 {file} | chpasswd -e"


@action("pass.reset")
@guided("Reset a password", "Who", "Password")
def reset(ui, w, target=None, **said):
    root = target == "root" or not target and re.search(r"\broot\b", getattr(ui, "typed", ""))
    name = "root" if root else who(ui, w, said.get("person") or target)
    word, made = w.password()
    change = not root and w.yes("At the next login", "They must choose their own at the next login", "They keep this one")
    save, back = keep_password(name)
    plan = [save, Run(["chpasswd"], data=f"{name}:{word}\n", undo=back, show="chpasswd   (with the password)")]
    if change:
        plan.append(Run(f"chage -d 0 {name}"))
    if system.have("faillock"):
        plan.append(Run(f"faillock --user {name} --reset", fine=True))
    if carry_out(ui, f"Give {name} a new password?", plan, f"{name} has a new password.", ["The old password stops working."]) and made:
        ui.page("The new password", f"Name:      {name}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


@action("pass.mine")
def mine(ui, target=None):
    if ui.may_change("change your password") and ui.interactive("passwd", note="Type your old password, and then the new one twice. Nothing shows while you type."):
        ui.say("Your password is still the old one.", bad=True)


@action("pass.force")
@guided("New password at next login", "Who")
def force(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    old = shadow(ui).get(name, [""] * 9)[2] or "-1"
    carry_out(ui, f"Ask {name} for a new password at the next login?", [Run(f"chage -d 0 {name}", undo=f"chage -d {old} {name}")],
              f"{name} must choose a new password at the next login.")


@action("pass.age")
@guided("How long a password lasts", "Who", "How many days")
def age(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    old = shadow(ui).get(name, [""] * 9)[4] or "99999"
    days = w.ask("How many days", "How many days may a password last? (0 for always)", "90",
                 given="0" if "never" in getattr(ui, "typed", "").lower() else None, check=is_number(0, 9999))
    carry_out(ui, f"Change how long the password of {name} lasts?", [Run(f"chage -M {-1 if days == '0' else days} {name}", undo=f"chage -M {old} {name}")],
              f"The password of {name} {'lasts for ever' if days == '0' else f'lasts {days} days'}.")


QUALITY = "/etc/security/pwquality.conf.d/jpp.conf"


@action("pass.rules")
@guided("Password rules", "Shortest length", "Kinds of characters")
def quality(ui, w, target=None, **said):
    if not need(ui, "libpam-pwquality", "This checks new passwords against your rules.", "pwscore"):
        return
    size = w.ask("Shortest length", "Shortest password, in characters:", "12", check=is_number(6, 64))
    kinds = w.pick("Kinds of characters", [("1", "Any   (long is what counts)"), ("2", "Two kinds   (like letters and numbers)"),
                                           ("3", "Three kinds   (also capitals)"), ("4", "All four   (also signs like ! and %)")])
    carry_out(ui, "Change the password rules?", [Put(QUALITY, f"# Written by j++.\nminlen = {size}\nminclass = {kinds}\nusercheck = 1\n", "644")],
              f"New passwords need at least {size} characters.", ["It counts for new passwords. The old ones stay valid.", "An admin can still set a simpler one for somebody else."])


FAIL = "/etc/security/faillock.conf"
PAM = {"/usr/share/pam-configs/jpp-faillock": """Name: Lock an account after wrong passwords (j++)
Default: no
Priority: 0
Auth-Type: Primary
Auth:
	[default=die]	pam_faillock.so authfail
""", "/usr/share/pam-configs/jpp-faillock-notify": """Name: Count wrong passwords (j++)
Default: no
Priority: 1024
Auth-Type: Primary
Auth:
	requisite	pam_faillock.so preauth
Account-Type: Primary
Account:
	required	pam_faillock.so
"""}


@action("pass.tries")
@guided("Lock after wrong passwords", "On or off", "How many tries", "For how long")
def tries(ui, w, target=None, **said):
    ok, now = look(ui, "grep", "-qs", "pam_faillock", "/etc/pam.d/common-auth")
    if w.pick("On or off", [(True, "Lock after wrong passwords"), (False, "Don't lock")] if not ok else
              [(True, "Change how many tries"), (False, "Turn it off   (it is on now)")]) is False:
        if not ok:
            ui.say("Accounts aren't locked after wrong passwords.")
            return
        carry_out(ui, "Don't lock after wrong passwords?", [Run("pam-auth-update --package --remove jpp-faillock jpp-faillock-notify",
                                                               undo="pam-auth-update --package --enable jpp-faillock jpp-faillock-notify")], "Accounts aren't locked after wrong passwords any more.")
        return
    n = w.ask("How many tries", "Lock after how many wrong passwords?", "5", check=is_number(3, 20))
    minutes = w.ask("For how long", "For how many minutes?", "10", check=is_number(1, 1440))
    text = re.sub(r"(?m)^\s*(deny|unlock_time)\s*=.*\n?", "", read(ui, FAIL) or "").rstrip("\n") + f"\ndeny = {n}\nunlock_time = {int(minutes) * 60}\n"
    carry_out(ui, "Lock accounts after wrong passwords?", [Put(FAIL, text)] + [Put(p, t) for p, t in PAM.items()] + [
        Run("pam-auth-update --package --enable jpp-faillock jpp-faillock-notify", undo="pam-auth-update --package --remove jpp-faillock jpp-faillock-notify"),
        Run("grep -q pam_faillock /etc/pam.d/common-auth")],
        f"After {n} wrong passwords an account is locked for {minutes} minutes.",
        ["Login keys keep working, and root is never locked. To let somebody in sooner, type: unlock NAME"])


@action("pass.check")
def check(ui, target=None):
    state, rows = shadow(ui), []
    if not state:
        ui.say("Only admins may see this.", bad=True)
        return
    for name in ["root"] + [p[0] for p in people()]:
        f = state.get(name)
        if not f:
            continue
        s = password_state(f)
        days = int(time.time() / 86400) - int(f[2]) if f[2].isdigit() and f[2] != "0" else None
        note = "Anybody can log in without a password! Type: reset password of " + name if s == "NO PASSWORD" else \
            "older than a year" if s == "set" and days and days > 365 else ""
        rows.append((name, s, f"{days} days" if days is not None and s == "set" else "-", f"{f[4]} days" if f[4].isdigit() and int(f[4]) < 9999 else "always", note))
    ui.page("Passwords", table(rows, ["Name", "Password", "Age", "Lasts", ""]))


# ---------- login keys ----------

def key_file(name):
    return os.path.join(pwd.getpwnam(name).pw_dir, ".ssh/authorized_keys")


def keys_of(ui, name):
    return [ln.strip() for ln in (read(ui, key_file(name)) or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def key_words(line):
    """What a key is called and how it can be recognised."""
    m = re.search(r"(ssh-\S+|ecdsa-\S+|sk-\S+)\s+(\S+)\s*(.*)", line)
    return (m.group(3) or "no name", m.group(1).replace("ssh-", ""), "..." + m.group(2)[-12:]) if m else (line[:40], "?", "")


def everybody():
    return ["root"] + [p[0] for p in people()]


@action("keys.list")
def key_list(ui, target=None, **said):
    only = said.get("person") or target
    found = [(n, k) for n in everybody() if not only or n == only for k in keys_of(ui, n)]
    ui.page("Login keys", table([(n, *key_words(k)) for n, k in found], ["Person", "Name of the key", "Kind", "Ends with"],
                                of=[Thing("key", n, key=k, title=f"Key of {n}: {key_words(k)[0]}") for n, k in found]) or "There are no login keys here yet. Type: add a login key")


@action("keys.add")
@guided("Add a login key", "Who", "The key")
def key_add(ui, w, target=None, **said):
    name = w.pick("Who", everybody()[::-1], given=said.get("person") or target or (system.me() if len(everybody()) < 3 else None))

    def public(text):
        if "/" in text and " " not in text.strip():
            text = read(ui, absolute(text)) or ""
            if "SSH2 PUBLIC KEY" in text:                       # saved by PuTTYgen
                code, text = system.run(["sh", "-c", "f=$(mktemp); cat > $f; ssh-keygen -i -f $f; rm $f"], input_text=text)
        return text.strip()

    def check(text):
        if "PRIVATE KEY" in text:
            return "That is the private key. Keep it to yourself, and give the public one."
        code, out = system.run(["ssh-keygen", "-l", "-f", "/dev/stdin"], input_text=public(text) + "\n")
        if code != 0:
            return "That isn't a public key. It starts with ssh-ed25519 or ssh-rsa. In PuTTYgen, copy the text of the box at the top."
        return "That key is there already." if any(public(text).split()[1] in k for k in keys_of(ui, name)) else None
    key = public(w.ask("The key", "Paste the public key, or the path of its file (.pub):", check=check))
    u, file = pwd.getpwnam(name), key_file(name)
    gid = u.pw_gid
    old = read(ui, file) or ""
    carry_out(ui, f"Let {name} log in with this key?", [
        Run(f"install -d -m 700 -o {u.pw_uid} -g {gid} {q(os.path.dirname(file))}"), Put(file, (old.rstrip("\n") + "\n" if old.strip() else "") + key + "\n", "600"),
        Run(f"chown {u.pw_uid}:{gid} {q(file)}")], f"{name} can log in with this key now.", [f"The key: {key_words(key)[0]}"])


def one_key(ui, w, target, said):
    """Ask for a login key. Returns (person, all keys of that person, the key)."""
    name = w.pick("Who", [n for n in everybody() if keys_of(ui, n)], given=said.get("person") or target, empty="There are no login keys here.")
    keys = keys_of(ui, name)
    return name, keys, w.pick("Which key", list(zip(keys, lines_of([key_words(k) for k in keys]))), given=said.get("key"))


def fingerprint(key):
    """(fingerprint, strength) of a public key."""
    code, out = system.run(["ssh-keygen", "-l", "-f", "/dev/stdin"], input_text=key + "\n")
    m = re.search(r"(\d+) (SHA256:\S+)", out)
    return (m.group(2), f"{m.group(1)} bits") if m else ("I can't read this key", "?")


@action("keys.whose")
@guided("Who a login key is for", "Who", "Which key")
def key_whose(ui, w, target=None, **said):
    name, keys, key = one_key(ui, w, target, said)
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "short-iso", "-t", "sshd", "-t", "sshd-session", "-g", re.escape(fingerprint(key)[0]), root=True, timeout=60)
    used = [ln for ln in out.splitlines() if "Accepted publickey" in ln]
    last = re.match(r"(\S+)T(\d\d:\d\d).* from (\S+)", used[-1]) if used else None
    limits = key.split(re.search(r"ssh-|ecdsa-|sk-|$", key).group() or "\0")[0].strip()
    ui.page(f"A login key of {name}", table([
        ("Lets in", f"{name}, without a password"), ("Name of the key", f"{key_words(key)[0]}   (usually who made it, and on which computer)"),
        ("Used last", f"{last.group(1)} {last.group(2)} from {last.group(3)}" if last else "not in the logs of this server"), ("Limits", limits or "none"),
        ("Other keys", system.many(len(keys) - 1, "other key") + f" of {name}")]), things=Thing("key", name, key=key, title=f"Key of {name}: {key_words(key)[0]}"))


@action("keys.finger")
@guided("Fingerprint of a login key", "Who", "Which key")
def key_finger(ui, w, target=None, **said):
    name, keys, key = one_key(ui, w, target, said)
    print_, bits = fingerprint(key)
    ui.page(f"Fingerprint of {key_words(key)[0]}", f"{print_}\n\n" + table([("Kind", key_words(key)[1]), ("Strength", bits), ("Lets in", name)]) +
            "\n\nTwo keys with the same fingerprint are the same key. On the computer of the owner, this shows it:\n\n    ssh-keygen -l -f ~/.ssh/id_ed25519.pub",
            things=Thing("key", name, key=key, title=f"Key of {name}: {key_words(key)[0]}"))


@action("keys.remove")
@guided("Remove a login key", "Who", "Which key")
def key_remove(ui, w, target=None, **said):
    name, keys, key = one_key(ui, w, target, said)
    if name == system.me() and len(keys) == 1:
        from . import security
        if security.setting(ui, "passwordauthentication") == "no":
            ui.say("That's your only key, and logging in with a password is off. You couldn't get back in.", bad=True)
            return
    text = "".join(ln for ln in (read(ui, key_file(name)) or "").splitlines(True) if ln.strip() != key)
    carry_out(ui, f"Remove this key of {name}?", [Put(key_file(name), text)], f"The key is removed. {name} has {len(keys) - 1} left.", [" ".join(key_words(key))])


@action("keys.make")
def key_make(ui, target=None):
    path = os.path.expanduser("~/.ssh/id_ed25519")
    if not os.path.exists(path):
        name = f"{system.me()}@{os.uname().nodename}"
        if not carry_out(ui, "Make a login key for you?", [
                Run("mkdir -p -m 700 ~/.ssh", root=False), Run(f"ssh-keygen -q -t ed25519 -N '' -C {q(name)} -f {q(path)}", undo=f"rm -f {q(path)} {q(path + '.pub')}", root=False)],
                "You have a login key now.", ["With it you can log in to other servers without a password."]):
            return
    ui.page("Your login key", f"This is the public part. Give it to the other server:\n\n{read(ui, path + '.pub')}\n"
            f"The private part stays here, in {path}. Never give that one away.\n\nj++ can put it on another server for you. Type: send my key to HOST")
