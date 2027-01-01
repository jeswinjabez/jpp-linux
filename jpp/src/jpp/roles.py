"""Roles: admin, operator and viewer, for people and for whole groups (also from the company directory).

Admins and operators get real rights in /etc/sudoers.d/jpp-roles, so the role also holds in a
normal shell. A viewer gets no admin rights at all, and j++ itself changes nothing for them.
"""
import grp
import json
import os
import re

from . import system
from .steps import Put, Run, action, carry_out, guided, need, table
from .things import Thing

FILE = "/etc/jpp/roles.json"
SUDO = "/etc/sudoers.d/jpp-roles"
NAMES = {"admin": "may do everything", "operator": "may start, stop and restart services and apps, and read logs", "viewer": "may only look"}
ORDER = ["admin", "operator", "viewer"]

# What an operator may run as admin. Each line is one exact shape, so nothing else gets through.
UNIT = r"[A-Za-z0-9@:_.-]+"
OPERATOR = [
    rf"/usr/bin/systemctl ^(start|stop|restart|reload|reset-failed) {UNIT}$",
    r"/usr/bin/ss ^-[Hatunlp]+$",
    rf"/usr/bin/docker ^(start|stop|restart|unpause|pause) {UNIT}$, /usr/bin/docker ^(ps|stats|logs|images)( [A-Za-z0-9@:_.=\{{\}}-]+)*$",
    rf"/usr/bin/podman ^(start|stop|restart|unpause|pause) {UNIT}$, /usr/bin/podman ^(ps|stats|logs|images)( [A-Za-z0-9@:_.=\{{\}}-]+)*$",
]
# Only options that read. Some others write files (--cursor-file) or delete logs (--vacuum-size).
LOGS = [r"/usr/bin/journalctl ^( ?(-[abefgknopqrtuS]+[0-9]*|--(no-pager|quiet|reverse|follow|dmesg|boot|no-hostname|(since|until|unit|priority|output|lines|grep|identifier)=[^ ]*)|[^ -][^ ]*))+$"]
# Units that give a shell, stop the whole server, or protect it.
NOT = [r"!/usr/bin/systemctl ^.*(debug-shell|emergency|rescue|poweroff|reboot|halt|kexec|suspend|hibernate|\.target|\.mount|\.slice|\.scope|\.socket).*$",
       r"!/usr/bin/systemctl ^stop (ufw|nftables|fail2ban|apparmor|auditd|ssh|sshd|dbus|systemd-.*)(\.service)?$"]


def load():
    """{"people": {name: role}, "groups": {name: role}}"""
    try:
        with open(FILE) as f:
            data = json.loads(system.saw(FILE, f.read()))
        return {k: {str(n): r for n, r in data.get(k, {}).items() if r in ORDER} for k in ("people", "groups")}
    except (OSError, ValueError, AttributeError):
        return {"people": {}, "groups": {}}


def of(name):
    """The role of a person: their own, or the strongest one of their groups."""
    data = load()
    if name in data["people"]:
        return data["people"][name]
    try:
        import pwd
        gids = os.getgrouplist(name, pwd.getpwnam(name).pw_gid)
    except KeyError:
        return ""
    names = set()
    for gid in gids if data["groups"] else []:
        try:
            names.add(grp.getgrgid(gid).gr_name)
        except KeyError:
            pass
    found = [r for g, r in data["groups"].items() if g in names]
    return min(found, key=ORDER.index) if found else ""


def mine():
    return "" if os.geteuid() == 0 else of(system.me())


def escaped(name):
    return re.sub(r"([\\ ,:=@!#()\"])", r"\\\1", name)


def rules(data):
    """The sudo file for these roles."""
    out = ["# Written by j++. To change it: j++, People and access, Roles.", "Cmnd_Alias JPP_OPERATOR = " + ", ".join(OPERATOR + NOT), "Cmnd_Alias JPP_LOGS = " + ", ".join(LOGS)]
    for kind, mark in (("people", ""), ("groups", "%")):
        for name, role in sorted(data[kind].items()):
            if role == "admin":
                out.append(f"{mark}{escaped(name)} ALL=(ALL:ALL) ALL")
            elif role == "operator":
                out.append(f"{mark}{escaped(name)} ALL=(root) JPP_OPERATOR, NOEXEC: JPP_LOGS")
    return "\n".join(out) + "\n"


def steps(data):
    return [Put(FILE, json.dumps(data, indent=2) + "\n", "644"), Put(SUDO, rules(data), "440"), Run(f"visudo -cf {SUDO}")]


def store(ui, data, title, done, lines, extra=()):
    ok = carry_out(ui, title, [*steps(data), *extra], done, lines)
    ui._role = None
    return ok


def rows():
    data = load()
    return [(n, "person", r) for n, r in sorted(data["people"].items())] + [(g, "group", r) for g, r in sorted(data["groups"].items())]


@action("roles.list")
def show(ui, target=None):
    admins = [(n, "person", "admin (group sudo)") for n in sorted(system.admins()) if n not in load()["people"]]
    text = table(admins + rows(), ["Who", "", "Role"], of=lambda r: Thing("role", r[0], role=r[2], title=f"{r[0]}: {r[2]}") if r[2] in ORDER else Thing("admin", r[0]))
    ui.page("Roles", text + "\n\nPeople without a role can use j++ for everything that their account may do."
            "\nTo give one, type: give a role. What each role may do: about roles")


@action("roles.who")
@guided("Who has a role", "Role")
def who_has(ui, w, target=None, **said):
    role = w.pick("Role", [(r, f"{r.capitalize()}   {NAMES[r]}") for r in ORDER], given=said.get("role") or target)
    data, found = load(), []
    found = [(n, "their own role") for n, r in sorted(data["people"].items()) if r == role]
    for g in (g for g, r in sorted(data["groups"].items()) if r == role):
        code, out = system.run(["getent", "group", g])
        members = [n for n in out.strip().split(":")[-1].split(",") if n] if code == 0 else []
        found += [(n, f"through the group {g}") for n in members if n not in data["people"] and of(n) == role] or [(f"(group {g})", "nobody in it, or the directory doesn't tell")]
    if role == "admin":
        found += [(n, "through the group sudo") for n in sorted(system.admins()) if n not in [f[0] for f in found]]
    ui.page(f"Who is {'an' if role[0] in 'ao' else 'a'} {role}", f"Who has this role {NAMES[role]}.\n\n" + (table(found, ["Who", "How"], of=lambda r: None if r[0].startswith("(") else Thing("person", r[0])) or "Nobody has this role."))


@action("roles.about")
def about(ui, target=None):
    ui.page("What each role may do", """## Admin
Everything: change settings, install software, add and remove people.

## Operator
Start, stop and restart services and containers, and read all logs.
Nothing else: no settings, no software, no people. Linux itself checks this, also outside j++.

## Viewer
Look at everything that is not secret. j++ changes nothing for a viewer.

A role can be for one person or for a whole group, also for a group from the company directory.
When somebody is in more groups, the strongest role counts. A role given to the person comes first.""")


@action("roles.give")
@guided("Give a role", "Person or group", "Who", "Role")
def give(ui, w, target=None, **said):
    from .people import groups, who
    name, words = said.get("person") or said.get("group") or target, getattr(ui, "typed", "").lower()
    if said.get("group") and not said.get("person") and system.run(["id", "-u", "--", said["group"]])[0] == 0:
        said = {"person": said["group"]}                # "give anita the role viewer": a person, not a group
    if said.get("person") and system.run(["id", "-u", "--", said["person"]])[0] != 0 and not _known_group(said["person"]):
        said = {"group": said["person"]}                # "make helpdesk an operator": a group, not a person
    kind = w.pick("Person or group", [("people", "One person"), ("groups", "A whole group"), ("company", "A group from the company directory")],
                  given="groups" if said.get("group") else "people" if said.get("person") else None)
    if kind == "people":
        name = who(ui, w, name, "Who")
    elif kind == "groups":
        names = [g for g, _ in groups() if g not in ("sudo", "www-data")]
        if name and name not in names and not _known_group(name):
            names.insert(0, name)                       # known to the company directory
        name = w.pick("Who", names, given=name, empty="There are no groups yet. Type: create a group")
    else:
        name, kind = w.ask("Who", "Name of the group in the company directory:", check=_known_group), "groups"
    role = "viewer" if re.search(r"\b(viewer|look|view)\b", words) else "operator" if "operator" in words else said.get("role")
    role = w.pick("Role", [(r, f"{r.capitalize()}   {NAMES[r]}") for r in ORDER], given=role)
    if not need(ui, "sudo", "sudo gives people exactly the rights of their role.", "sudo"):
        return
    if role == "operator" and not regular():
        ui.say("The sudo on this server is too old for the role operator. It needs Debian 12 or newer.", bad=True)
        return
    data, extra, lines = load(), [], [f"{name} {NAMES[role]}."]
    data[kind][name] = role
    if kind == "people" and role != "admin" and name in system.admins():
        extra = [Run(f"gpasswd -d {name} sudo", undo=f"gpasswd -a {name} sudo")]
        lines.append(f"{name} is an admin now, and loses that.")
    store(ui, data, f"Make {name} {'an' if role[0] in 'ao' else 'a'} {role}?", f"{name} is {'an' if role[0] in 'ao' else 'a'} {role} now, from the next login on.", lines, extra)


def _known_group(name):
    try:
        grp.getgrnam(name)
        return None
    except KeyError:
        return f"This server doesn't know a group {name}. Is it connected to the company directory? Type: company login status"


def regular():
    """Does this sudo understand the exact shapes (1.9.10 and newer)?"""
    code, out = system.run(["sudo", "-V"], plain=True)
    m = re.search(r"version (\d+)\.(\d+)\.(\d+)", out)
    return bool(m) and tuple(map(int, m.groups())) >= (1, 9, 10)


@action("roles.take")
@guided("Take a role away", "Who")
def take(ui, w, target=None, **said):
    found = rows()
    name = w.pick("Who", [(n, f"{n}   {r}") for n, _, r in found], given=said.get("person") or target, empty="Nobody has a role yet.")
    data = load()
    role = data["people"].pop(name, None) or data["groups"].pop(name, None)
    store(ui, data, f"Take the role {role} away from {name}?", f"{name} has no role any more.", ["The account stays, with the rights of a normal person."])
